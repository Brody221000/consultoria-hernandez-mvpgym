"""
Test para verificar que la rotación de alimentos funciona correctamente.
- Plan 1: Cliente X con datos A → Rotación 1
- Plan 2: Cliente X con datos A → Rotación 2 (diferente)
- Plan 3: Cliente X con datos A → Rotación 3 (diferente)
"""

import sys
import os

base_dir = os.path.dirname(__file__)
sys.path.insert(0, base_dir)

try:
    import MVPGYMS
    
    print("=" * 80)
    print("🔄 TEST: ROTACIÓN DE ALIMENTOS - Mismo cliente con diferentes plan_numero")
    print("=" * 80 + "\n")
    
    # Cliente con datos fijos
    cliente = MVPGYMS.ClienteEvaluacion(
        nombre="Juan Pérez",
        edad=30,
        estatura_cm=175,
        peso_kg=75,
        grasa_corporal_pct=18,
        nivel_actividad="moderada",
        objetivo="mantenimiento"
    )
    
    # Calcular macros
    cliente = MVPGYMS.MotorNutricional.calcular_motor(cliente)
    
    # Generar 4 planes con el MISMO cliente pero DIFERENTE plan_numero
    planes = {}
    for plan_num in [1, 2, 3, 4]:
        print(f"\n{'='*80}")
        print(f"Generando Plan #{plan_num}")
        print(f"{'='*80}\n")
        
        plan = MVPGYMS.ConstructorPlanNuevo.construir(cliente, plan_numero=plan_num)
        planes[plan_num] = plan
        
        # Mostrar alimentos de Desayuno para cada plan
        desayuno = plan['desayuno']
        alimentos_desayuno = list(desayuno['alimentos'].keys())
        kcal_desayuno = desayuno['kcal_real']
        
        print(f"Plan #{plan_num}:")
        print(f"  Desayuno alimentos: {alimentos_desayuno}")
        print(f"  Desayuno kcal: {kcal_desayuno:.0f}")
        print()
    
    # Comparar planes para verificar que son diferentes
    print(f"\n{'='*80}")
    print("📊 ANÁLISIS DE ROTACIÓN")
    print(f"{'='*80}\n")
    
    # Comparar Plan 1 vs Plan 2
    desayuno_plan1 = set(planes[1]['desayuno']['alimentos'].keys())
    desayuno_plan2 = set(planes[2]['desayuno']['alimentos'].keys())
    desayuno_plan3 = set(planes[3]['desayuno']['alimentos'].keys())
    desayuno_plan4 = set(planes[4]['desayuno']['alimentos'].keys())
    
    # Contar diferencias
    diff_1_2 = len(desayuno_plan1 - desayuno_plan2) + len(desayuno_plan2 - desayuno_plan1)
    diff_1_3 = len(desayuno_plan1 - desayuno_plan3) + len(desayuno_plan3 - desayuno_plan1)
    diff_1_4 = len(desayuno_plan1 - desayuno_plan4) + len(desayuno_plan4 - desayuno_plan1)
    
    all_different = (
        desayuno_plan1 != desayuno_plan2 and
        desayuno_plan2 != desayuno_plan3 and
        desayuno_plan3 != desayuno_plan4 and
        desayuno_plan1 != desayuno_plan3 and
        desayuno_plan1 != desayuno_plan4 and
        desayuno_plan2 != desayuno_plan4
    )
    
    print(f"Alimentos diferentes entre Plan 1 y Plan 2: {diff_1_2}")
    print(f"Alimentos diferentes entre Plan 1 y Plan 3: {diff_1_3}")
    print(f"Alimentos diferentes entre Plan 1 y Plan 4: {diff_1_4}")
    print()
    
    if all_different or (diff_1_2 > 0 and diff_1_3 > 0 and diff_1_4 > 0):
        print("✅ ROTACIÓN FUNCIONANDO: Los planes tienen alimentos diferentes")
        print("   Plan #1 → Plan #2 → Plan #3 → Plan #4 = Rotaciones diferentes")
    else:
        print("❌ PROBLEMA: Los planes tienen los mismos alimentos")
        print("   Esto no es lo esperado, deberían ser diferentes")
    
    print()
    print(f"{'='*80}\n")
    
except Exception as e:
    print(f"❌ ERROR: {e}")
    import traceback
    traceback.print_exc()
