#include <WiFi.h>
#include <WebServer.h>

// --- WIFI CONFIGURATION ---
const char* ssid = "TULIS_NAMA_WIFI_KAMU_DISINI";      
const char* password = "TULIS_PASS_WIFI_KAMU_DISINI";

WebServer server(80);

// --- RELAY PIN CONFIGURATION ---
// Sesuaikan dengan kabel jumper yang terhubung
const int relay1 = 25; // Computer Lab 1
const int relay2 = 26; // Computer Lab 2
const int relay3 = 27; // Computer Lab 3
const int relay4 = 14; // Computer Lab 4

void setup() {
  Serial.begin(115200);

  // 1. PREVENT RELAY FROM TURNING ON AT BOOT (ANTI-GHOST BOOTING)
  // Tulis HIGH (Mati) DULU sebelum pin dijadikan OUTPUT
  digitalWrite(relay1, HIGH);
  digitalWrite(relay2, HIGH);
  digitalWrite(relay3, HIGH);
  digitalWrite(relay4, HIGH);

  // 2. NOW SET PINS AS OUTPUT
  pinMode(relay1, OUTPUT);
  pinMode(relay2, OUTPUT);
  pinMode(relay3, OUTPUT);
  pinMode(relay4, OUTPUT);

  // --- PERBAIKAN KONEKSI WIFI ---
  Serial.println("Connecting to WiFi...");
  
  // Paksa ESP32 menjadi mode penerima sinyal (Station)
  WiFi.mode(WIFI_STA); 
  // Putuskan koneksi yang mungkin tersangkut di memori sebelumnya
  WiFi.disconnect();   
  delay(100);

  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nSuccessfully Connected!");
  Serial.print("ESP32 IP Address: ");
  Serial.println(WiFi.localIP());

  // --- CONTROL ENDPOINT (Menerima Perintah dari Telegram via Python) ---
  server.on("/control", []() {
    String state = server.arg("state"); // ON atau OFF
    String relay = server.arg("relay"); // 1, 2, 3, 4, ALL, atau kombinasi "2,3"
    String msg = "";

    // LOGIKA ACTIVE-LOW: "ON" ngirim sinyal LOW (0), "OFF" ngirim HIGH (1)
    int val = (state == "ON") ? LOW : HIGH; 

    if (relay == "ALL") {
      digitalWrite(relay1, val);
      digitalWrite(relay2, val);
      digitalWrite(relay3, val);
      digitalWrite(relay4, val);
      msg = "Success: ALL Computer Labs turned " + state;
    } 
    else {
      bool labFound = false;
      String activated_labs = "";
      
      // indexOf akan mencari keberadaan angka di dalam teks. 
      // Jadi jika relay = "2,3", maka Lab 2 dan 3 akan tereksekusi.
      if (relay.indexOf("1") >= 0) { digitalWrite(relay1, val); activated_labs += "1 "; labFound = true; }
      if (relay.indexOf("2") >= 0) { digitalWrite(relay2, val); activated_labs += "2 "; labFound = true; }
      if (relay.indexOf("3") >= 0) { digitalWrite(relay3, val); activated_labs += "3 "; labFound = true; }
      if (relay.indexOf("4") >= 0) { digitalWrite(relay4, val); activated_labs += "4 "; labFound = true; }
      
      if (labFound) {
        msg = "Success: Computer Lab " + activated_labs + "turned " + state;
      } else {
        msg = "Error: Unknown Target Relay.";
      }
    }

    server.send(200, "text/plain", msg);
  });

  // --- STATUS ENDPOINT (Kirim Laporan ke Python) ---
  server.on("/status", []() {
    // Karena relay active-low, pin LOW berarti power sedang ON
    String r1_status = (digitalRead(relay1) == LOW) ? "ON" : "OFF";
    String r2_status = (digitalRead(relay2) == LOW) ? "ON" : "OFF";
    String r3_status = (digitalRead(relay3) == LOW) ? "ON" : "OFF";
    String r4_status = (digitalRead(relay4) == LOW) ? "ON" : "OFF";

    // Format JSON agar mudah dibaca oleh Python (JANGAN DIUBAH KEY-NYA)
    String json = "{";
    json += "\"relay1\":\"" + r1_status + "\",";
    json += "\"relay2\":\"" + r2_status + "\",";
    json += "\"relay3\":\"" + r3_status + "\",";
    json += "\"relay4\":\"" + r4_status + "\"";
    json += "}";

    server.send(200, "application/json", json);
  });

  server.begin();
}

void loop() {
  server.handleClient();
}