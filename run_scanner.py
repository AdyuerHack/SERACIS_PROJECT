import sys
import logging
from expiration_scanner import scan_expirations
from config import settings

logging.basicConfig(level=logging.INFO)

def run_test_scan():
    print(f"🔄 Ejecutando Expiration Scanner (Límite: {settings.EXAM_EXPIRY_DAYS} días)...")
    resumen = scan_expirations()
    
    import json
    print("\n--- RESULTADO DEL SCAN ---")
    print(json.dumps(resumen, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    run_test_scan()
