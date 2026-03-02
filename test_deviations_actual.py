"""
Test para verificar las desviaciones REALES en comida y almuerzo.
"""

import sys
import os

# Setup paths
base_dir = os.path.dirname(__file__)
sys.path.insert(0, base_dir)

try:
    import MVPGYMS  # type: ignore
    
    deviations = {
        'desayuno': [],
        'almuerzo': [],
        'comida': [],
        'cena': []
    }
    
    print("=" * 80)
    print("Generando 10 planes para verificar desviaciones en COMIDA y ALMUERZO")
    print("=" * 80 + "\n")
    
    for plan_num in range(1, 11):
        # Crear cliente
        cliente = MVPGYMS.ClienteEvaluacion(
            nombre=f"Test {plan_num}",
            edad=30,
            estatura_cm=175,
            peso_kg=80,
            grasa_corporal_pct=18,
            nivel_actividad="moderada",
            objetivo="mantenimiento"
        )
        
        # Calcular motor
        cliente = MVPGYMS.MotorNutricional.calcular_motor(cliente)
        
        # Generar plan (sistema determinista - sin gestor externo)
        plan = MVPGYMS.ConstructorPlanNuevo.construir(cliente, plan_numero=1)
        
        # Recolectar desviaciones
        for comida_name in ['desayuno', 'almuerzo', 'comida', 'cena']:
            if comida_name in plan:
                comida = plan[comida_name]
                desv = comida.get('desviacion_pct', 0)
                if comida_name in deviations:
                    deviations[comida_name].append(desv)
        
        # Mostrar para cada plan
        print(f"Plan {plan_num}:")
        for meal in ['desayuno', 'almuerzo', 'comida', 'cena']:
            if meal in plan:
                desv = plan[meal].get('desviacion_pct', 0)
                status = "[OK]" if abs(desv) <= 3 else "[ERROR]"
                print(f"  {meal:12s}: {desv:7.2f}% {status}")
        print()
    
    # mostrar resumen
    print("=" * 80)
    print("RESUMEN DE DESVIACIONES")
    print("=" * 80 + "\n")
    
    for comida_name in ['desayuno', 'almuerzo', 'comida', 'cena']:
        devs = deviations[comida_name]
        if devs:
            avg = sum(devs) / len(devs)
            max_dev = max(devs)
            min_dev = min(devs)
            exceeds = sum(1 for d in devs if abs(d) > 3)
            
            print(f"{comida_name.upper()}:")
            print(f"  Promedio:  {avg:7.2f}%")
            print(f"  Maximo:    {max_dev:7.2f}%")
            print(f"  Minimo:    {min_dev:7.2f}%")
            print(f"  Fuera rango (>3%): {exceeds}/10")
            
            if avg <= 3:
                print(f"  STATUS: [OK] Dentro de rango")
            else:
                print(f"  STATUS: [ERROR] Fuera de rango!")
            print()
    
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()
