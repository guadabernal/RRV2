const int LED = 9;

long period = 0, slotMs = 300;
unsigned long start = 0, beat = 0;
int level = -1;

void setup() {
  pinMode(LED, OUTPUT);
  Serial.begin(115200);
  Serial.setTimeout(100);
}

void loop() {
  if (Serial.available()) {
    period = Serial.parseInt();
    slotMs = Serial.parseInt();
    while (Serial.available()) Serial.read();
    start = millis();
  }
  int on = period > 1 && slotMs > 0 && (millis() - start) / slotMs % period == 0;
  if (on != level || millis() - beat >= 200) {
    digitalWrite(LED, on);
    level = on;
    beat = millis();
    Serial.print(micros());
    Serial.print(' ');
    Serial.println(on);
  }
}
