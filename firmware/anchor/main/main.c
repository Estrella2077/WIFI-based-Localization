#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_netif_ip_addr.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"

#define WIFI_UPLINK_SSID      "YOUR_WIFI_SSID"
#define WIFI_UPLINK_PASSWORD  "YOUR_WIFI_PASSWORD"
#define WIFI_ANCHOR_SOFTAP_SSID "POS_A1"
#define WIFI_ANCHOR_SOFTAP_PASSWORD ""
#define WIFI_ANCHOR_ID        "A1"
#define WIFI_ANCHOR_X_M       0.0
#define WIFI_ANCHOR_Y_M       0.0
#define WIFI_ANCHOR_CHANNEL   1
#define WIFI_ANCHOR_TX_POWER  20
#define MQTT_BROKER_URI       "mqtt://YOUR_PC_IP:1884"

#define WIFI_CONNECTED_BIT BIT0
#define MQTT_CONNECTED_BIT BIT1

static const char *TAG = "wifi_pos_anchor";
static EventGroupHandle_t s_wifi_event_group;
static esp_mqtt_client_handle_t s_mqtt_client;
static char s_last_ip[16] = "";

static void wifi_event_handler(
    void *arg,
    esp_event_base_t event_base,
    int32_t event_id,
    void *event_data
) {
    if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (event_base == WIFI_EVENT && event_id == WIFI_EVENT_STA_DISCONNECTED) {
        xEventGroupClearBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        esp_wifi_connect();
        ESP_LOGW(TAG, "Disconnected from uplink, retrying");
    } else if (event_base == IP_EVENT && event_id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *event = (const ip_event_got_ip_t *)event_data;
        snprintf(s_last_ip, sizeof(s_last_ip), IPSTR, IP2STR(&event->ip_info.ip));
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        ESP_LOGI(TAG, "Uplink IP: %s", s_last_ip);
    }
}

static void init_wifi(void) {
    s_wifi_event_group = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        WIFI_EVENT,
        ESP_EVENT_ANY_ID,
        &wifi_event_handler,
        NULL,
        NULL
    ));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT,
        IP_EVENT_STA_GOT_IP,
        &wifi_event_handler,
        NULL,
        NULL
    ));

    wifi_config_t sta_config = {
        .sta = {
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
            .pmf_cfg = {
                .capable = true,
                .required = false,
            },
        },
    };
    strncpy((char *)sta_config.sta.ssid, WIFI_UPLINK_SSID, sizeof(sta_config.sta.ssid));
    strncpy((char *)sta_config.sta.password, WIFI_UPLINK_PASSWORD, sizeof(sta_config.sta.password));

    wifi_config_t ap_config = {
        .ap = {
            .ssid_len = strlen(WIFI_ANCHOR_SOFTAP_SSID),
            .channel = WIFI_ANCHOR_CHANNEL,
            .max_connection = 4,
            .authmode = WIFI_AUTH_OPEN,
            .pmf_cfg = {
                .required = false,
            },
        },
    };
    strncpy((char *)ap_config.ap.ssid, WIFI_ANCHOR_SOFTAP_SSID, sizeof(ap_config.ap.ssid));
    if (strlen(WIFI_ANCHOR_SOFTAP_PASSWORD) > 0) {
        ap_config.ap.authmode = WIFI_AUTH_WPA2_PSK;
        strncpy((char *)ap_config.ap.password, WIFI_ANCHOR_SOFTAP_PASSWORD, sizeof(ap_config.ap.password));
    }

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_config));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_config));
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    ESP_ERROR_CHECK(esp_wifi_start());
}

static void mqtt_event_handler(
    void *handler_args,
    esp_event_base_t base,
    int32_t event_id,
    void *event_data
) {
    if (event_id == MQTT_EVENT_CONNECTED) {
        xEventGroupSetBits(s_wifi_event_group, MQTT_CONNECTED_BIT);
        ESP_LOGI(TAG, "MQTT connected");
    } else if (event_id == MQTT_EVENT_DISCONNECTED) {
        xEventGroupClearBits(s_wifi_event_group, MQTT_CONNECTED_BIT);
        ESP_LOGW(TAG, "MQTT disconnected");
    }
}

static void init_mqtt(void) {
    esp_mqtt_client_config_t mqtt_cfg = {
        .broker.address.uri = MQTT_BROKER_URI,
    };
    s_mqtt_client = esp_mqtt_client_init(&mqtt_cfg);
    esp_mqtt_client_register_event(s_mqtt_client, ESP_EVENT_ANY_ID, mqtt_event_handler, NULL);
    esp_mqtt_client_start(s_mqtt_client);
}

static void heartbeat_task(void *pvParameters) {
    char topic[64];
    snprintf(topic, sizeof(topic), "wifi-pos/anchors/%s/heartbeat", WIFI_ANCHOR_ID);
    ESP_LOGI(TAG, "Heartbeat task started, topic=%s", topic);

    while (1) {
        EventBits_t bits = xEventGroupWaitBits(
            s_wifi_event_group,
            WIFI_CONNECTED_BIT | MQTT_CONNECTED_BIT,
            pdFALSE,
            pdTRUE,
            pdMS_TO_TICKS(5000)
        );
        if ((bits & (WIFI_CONNECTED_BIT | MQTT_CONNECTED_BIT)) != (WIFI_CONNECTED_BIT | MQTT_CONNECTED_BIT)) {
            ESP_LOGW(TAG, "Waiting for WiFi and MQTT connection before heartbeat");
            continue;
        }

        cJSON *root = cJSON_CreateObject();
        cJSON_AddStringToObject(root, "anchor_id", WIFI_ANCHOR_ID);
        cJSON_AddStringToObject(root, "ssid", WIFI_ANCHOR_SOFTAP_SSID);
        cJSON_AddNumberToObject(root, "x", WIFI_ANCHOR_X_M);
        cJSON_AddNumberToObject(root, "y", WIFI_ANCHOR_Y_M);
        cJSON_AddNumberToObject(root, "channel", WIFI_ANCHOR_CHANNEL);
        cJSON_AddNumberToObject(root, "tx_power", WIFI_ANCHOR_TX_POWER);
        cJSON_AddStringToObject(root, "status", "online");
        cJSON_AddStringToObject(root, "ip", s_last_ip[0] ? s_last_ip : "0.0.0.0");

        char *payload = cJSON_PrintUnformatted(root);
        if (payload != NULL && s_mqtt_client != NULL) {
            esp_mqtt_client_publish(s_mqtt_client, topic, payload, 0, 0, 0);
        }

        cJSON_free(payload);
        cJSON_Delete(root);
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}

void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    init_wifi();
    xEventGroupWaitBits(s_wifi_event_group, WIFI_CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);
    init_mqtt();
    xTaskCreate(heartbeat_task, "heartbeat_task", 4096, NULL, 5, NULL);
}
