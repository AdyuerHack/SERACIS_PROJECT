import sys
from erp_adapter import odoo
from datetime import datetime

def test_integration():
    print("🔄 Conectando a Odoo (Vía VitalSync) y obteniendo un empleado...")
    emp = odoo.get_random_employee()
    
    if not emp:
        print("❌ No se encontraron empleados en Odoo. Crea al menos un empleado antes de probar.")
        sys.exit(1)

    print(f"\n👤 Usando el empleado: {emp['name']} (ID: {emp['id']})")
    print("⚙️ Creando examen médico de prueba...")
    
    try:
        from datetime import timedelta
        # Asignamos una fecha de hace 340 días, para que esté próximo a vencer (restan 25 días para 365)
        fecha_examen = (datetime.now() - timedelta(days=340)).strftime('%Y-%m-%d')
        exam_id = odoo.create_medical_exam(
            employee_id=emp['id'],
            exam_date=fecha_examen,
            exam_type="ingreso",
            result="apto",
            description="Examen insertado con fecha antigua para comprobar 30-day expiration scanner."
        )
        print(f"\n✅ ¡ÉXITO! Examen guardado en Odoo con el ID: {exam_id} y fecha: {fecha_examen}")
        print(f"\n👉 Ve a Odoo > Empleados > Exámenes Médicos para verlo.")
    except Exception as e:
        print("\n⚠️ Ocurrió un error al intentar crear el examen:")
        print(str(e))
        print("\n💡 IMPORTANTE: Asegúrate de haber instalado el módulo 'VitalSync Medical Exams' desde la interfaz de Odoo.")

if __name__ == "__main__":
    test_integration()
