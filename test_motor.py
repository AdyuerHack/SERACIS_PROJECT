from fastapi.testclient import TestClient
from main import app
import json

client = TestClient(app)

print("1. Reseteando demo...")
r_reset = client.post("/api/demo/reset")
print(r_reset.json())

print("\n2. Corriendo Expiration Scanner...")
r_scan = client.post("/api/cron/scan-expirations")
print(json.dumps(r_scan.json(), indent=2))

print("\n3. Corriendo Motor de Programación...")
r_motor = client.post("/api/cron/motor-programacion")
print(json.dumps(r_motor.json(), indent=2))

print("\n4. Verificando estado en Dashboard API...")
r_dash = client.get("/api/demo/estado-actual")
print(json.dumps(r_dash.json(), indent=2))
