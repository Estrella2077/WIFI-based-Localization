#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"

#define WIFI_UPLINK_SSID      "YOUR_WIFI_SSID"
#define WIFI_UPLINK_PASSWORD  "YOUR_WIFI_PASSWORD"
#define MQTT_BROKER_URI       "mqtt://YOUR_PC_IP:1884"
#define WIFI_TAG_ID           "T1"
#define WIFI_SCAN_INTERVAL_MS 1000
#define WIFI_SCAN_CHANNEL     0
#define ANCHOR_COUNT          4
#define RSSI_WINDOW           5

static const char *TAG = "wifi_pos_tag";
static EventGroupHandle_t s_wifi_event_group;
static esp_mqtt_client_handle_t s_mqtt_client;
static const char *s_anchor_ids[ANCHOR_COUNT] = {"A1", "A2", "A3", "A4"};
static const char *s_anchor_ssids[ANCHOR_COUNT] = {"POS_A1", "POS_A2", "POS_A3", "POS_A4"};
static int s_rssi_samples[ANCHOR_COUNT][RSSI_WINDOW];
static size_t s_rssi_counts[ANCHOR_COUNT];
static size_t s_rssi_indices[ANCHOR_COUNT];

#define WIFI_CONNECTED_BIT BIT0
#define MQTT_CONNECTED_BIT BIT1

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
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        ESP_LOGI(TAG, "Uplink connected");
    }
}

static void init_wifi(void) {
    s_wifi_event_group = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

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
            .scan_method = WIFI_ALL_CHANNEL_SCAN,
            .sort_method = WIFI_CONNECT_AP_BY_SIGNAL,
            .threshold.authmode = WIFI_AUTH_WPA2_PSK,
            .pmf_cfg = {
                .capable = true,
                .required = false,
            },
        },
    };
    strncpy((char *)sta_config.sta.ssid, WIFI_UPLINK_SSID, sizeof(sta_config.sta.ssid));
    strncpy((char *)sta_config.sta.password, WIFI_UPLINK_PASSWORD, sizeof(sta_config.sta.password));

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &sta_config));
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

static int find_anchor_index(const char *ssid) {
    for (int i = 0; i < ANCHOR_COUNT; ++i) {
        if (strcmp(ssid, s_anchor_ssids[i]) == 0) {
            return i;
        }
    }
    return -1;
}

static float moving_average_push(int anchor_index, int value) {
    size_t insert_index = s_rssi_indices[anchor_index] % RSSI_WINDOW;
    s_rssi_samples[anchor_index][insert_index] = value;
    s_rssi_indices[anchor_index] = (s_rssi_indices[anchor_index] + 1) % RSSI_WINDOW;
    if (s_rssi_counts[anchor_index] < RSSI_WINDOW) {
        s_rssi_counts[anchor_index]++;
    }

    int total = 0;
    for (size_t i = 0; i < s_rssi_counts[anchor_index]; ++i) {
        total += s_rssi_samples[anchor_index][i];
    }
    return (float)total / (float)s_rssi_counts[anchor_index];
}

static void publish_scan(wifi_ap_record_t *records, uint16_t record_count) {
    bool found[ANCHOR_COUNT] = {false};
    float averaged_rssi[ANCHOR_COUNT] = {0.0f};

    for (uint16_t i = 0; i < record_count; ++i) {
        int anchor_index = find_anchor_index((const char *)records[i].ssid);
        if (anchor_index < 0) {
            continue;
        }
        found[anchor_index] = true;
        averaged_rssi[anchor_index] = moving_average_push(anchor_index, records[i].rssi);
    }

    cJSON *root = cJSON_CreateObject();
    cJSON *rssis = cJSON_AddObjectToObject(root, "rssis");
    cJSON_AddStringToObject(root, "tag_id", WIFI_TAG_ID);

    for (int i = 0; i < ANCHOR_COUNT; ++i) {
        if (found[i]) {
            cJSON_AddNumberToObject(rssis, s_anchor_ids[i], averaged_rssi[i]);
        } else {
            cJSON_AddNullToObject(rssis, s_anchor_ids[i]);
        }
    }

    char topic[64];
    snprintf(topic, sizeof(topic), "wifi-pos/tag/%s/scan", WIFI_TAG_ID);
    char *payload = cJSON_PrintUnformatted(root);
    if (payload != NULL && s_mqtt_client != NULL) {
        esp_mqtt_client_publish(s_mqtt_client, topic, payload, 0, 0, 0);
    }

    cJSON_free(payload);
    cJSON_Delete(root);
}

static void scan_task(void *pvParameters) {
    wifi_scan_config_t scan_config = {
        .ssid = NULL,
        .bssid = NULL,
        .channel = WIFI_SCAN_CHANNEL,
        .show_hidden = true,
        .scan_type = WIFI_SCAN_TYPE_ACTIVE,
    };

    while (1) {
        xEventGroupWaitBits(
            s_wifi_event_group,
            WIFI_CONNECTED_BIT | MQTT_CONNECTED_BIT,
            pdFALSE,
            pdTRUE,
            portMAX_DELAY
        );
        ESP_ERROR_CHECK(esp_wifi_scan_start(&scan_config, true));

        uint16_t ap_count = 0;
        ESP_ERROR_CHECK(esp_wifi_scan_get_ap_num(&ap_count));
        uint16_t max_records = ap_count > 32 ? 32 : ap_count;
        wifi_ap_record_t records[32];
        memset(records, 0, sizeof(records));
        ESP_ERROR_CHECK(esp_wifi_scan_get_ap_records(&max_records, records));
        publish_scan(records, max_records);
        vTaskDelay(pdMS_TO_TICKS(WIFI_SCAN_INTERVAL_MS));
    }
}

void app_main(void) {
    ESP_ERROR_CHECK(nvs_flash_init());
    init_wifi();
    xEventGroupWaitBits(s_wifi_event_group, WIFI_CONNECTED_BIT, pdFALSE, pdTRUE, portMAX_DELAY);
    init_mqtt();
    xTaskCreate(scan_task, "scan_task", 6144, NULL, 5, NULL);
}
