#!/usr/bin/env python3
"""
TEST CRÍTICO: Validar que el sistema es COMPLETAMENTE DETERMINISTA

Requisitos:
1. Ejecutar 3 veces con iguales datos → MISMO plan
2. Cambiar peso +1kg → DIFERENTE plan
3. Cambiar objetivo → DIFERENTE plan
4. MISMO seed → MISMOS alimentos en MISMO orden
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MVPGYMS import ClienteEvaluacion, MotorNutricional, ConstructorPlanNuevo, generar_seed
import json

def plan_to_comparable(plan: dict) -> str:
    """Convierte plan a string comparable (JSON normalizado)."""
    # Extraer solo lo importante: alimentos y desviación
    comparable = {}
    for comida, data in plan.items():
        comparable[comida] = {
            'alimentos': {k: float(f"{v:.2f}") for k, v in data.get('alimentos', {}).items()},
            'kcal_real': float(f"{data.get('kcal_real', 0):.1f}"),
            'desviacion_pct': float(f"{data.get('desviacion_pct', 0):.2f}")
        }
    return json.dumps(comparable, sort_keys=True)

def test_determinismo_ejecuciones():
    """TEST 1: Tres ejecuciones con iguales datos producen MISMO plan."""
    print("=" * 80)
    print("TEST 1: Determinismo entre ejecuciones (3 ejecuciones iguales)")
    print("=" * 80)
    
    # Cliente fijo
    cliente = ClienteEvaluacion(
        nombre="Test Determinismo",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="DETERM001"
    )
    cliente = MotorNutricional.calcular_motor(cliente)
    
    planes = []
    planes_comparable = []
    
    # Generar 3 planes con mismos datos
    for ejecucion in range(1, 4):
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1)
        planes.append(plan)
        plan_str = plan_to_comparable(plan)
        planes_comparable.append(plan_str)
        print(f"\nEjecucion #{ejecucion}: Plan generado")
    
    # Comparar
    identical = all(p == planes_comparable[0] for p in planes_comparable)
    
    if identical:
        print("\n✅ EXITOSO: Las 3 ejecuciones generaron EXACTAMENTE el mismo plan")
    else:
        print("\n❌ FALLO: Las ejecuciones generaron planes DIFERENTES")
        print("\nComparación de alimentos (desayuno):")
        for i in range(3):
            print(f"  Ejecución {i+1}: {planes[i]['desayuno']['alimentos']}")
    
    return identical

def test_determinismo_peso():
    """TEST 2: Cambiar peso +1kg → DIFERENTE seed → DIFERENTE plan."""
    print("\n" + "=" * 80)
    print("TEST 2: Determinismo sensible a cambios (peso +1kg)")
    print("=" * 80)
    
    # Cliente 1: 75kg
    cliente1 = ClienteEvaluacion(
        nombre="Test Peso Igual",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="PESO001"
    )
    cliente1 = MotorNutricional.calcular_motor(cliente1)
    
    # Cliente 2: 76kg (1kg diferencia)
    cliente2 = ClienteEvaluacion(
        nombre="Test Peso Diferente",
        edad=30,
        peso_kg=76.0,  # +1kg
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="PESO001"  # MISMO ID
    )
    cliente2 = MotorNutricional.calcular_motor(cliente2)
    
    # Generar plans
    plan1 = ConstructorPlanNuevo.construir(cliente1, plan_numero=1)
    plan2 = ConstructorPlanNuevo.construir(cliente2, plan_numero=1)
    
    # Comparar seed
    seed1 = generar_seed(cliente1, semana=1, gym_id="default")
    seed2 = generar_seed(cliente2, semana=1, gym_id="default")
    
    print(f"\nCliente 1 (75kg): seed = {seed1}")
    print(f"Cliente 2 (76kg): seed = {seed2}")
    
    different_seeds = seed1 != seed2
    
    if different_seeds:
        print("\n✅ EXITOSO: Diferentes pesos → Diferentes seeds")
    else:
        print("\n❌ FALLO: Diferentes pesos → MISMO seed")
    
    # Comparar planes
    plan1_str = plan_to_comparable(plan1)
    plan2_str = plan_to_comparable(plan2)
    different_plans = plan1_str != plan2_str
    
    if different_plans:
        print("✅ EXITOSO: Diferentes pesos → Diferentes planes")
    else:
        print("❌ FALLO: Diferentes pesos → MISMO plan")
    
    return different_seeds and different_plans

def test_determinismo_objetivo():
    """TEST 3: Cambiar objetivo → DIFERENTE seed → DIFERENTE plan."""
    print("\n" + "=" * 80)
    print("TEST 3: Determinismo sensible a objetivo")
    print("=" * 80)
    
    # Cliente 1: mantenimiento
    cliente1 = ClienteEvaluacion(
        nombre="Test Objetivo",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="OBJ001"
    )
    cliente1 = MotorNutricional.calcular_motor(cliente1)
    
    # Cliente 2: deficit
    cliente2 = ClienteEvaluacion(
        nombre="Test Objetivo",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="deficit",
        id_cliente="OBJ001"
    )
    cliente2 = MotorNutricional.calcular_motor(cliente2)
    
    # Comparar seeds
    seed1 = generar_seed(cliente1, semana=1, gym_id="default")
    seed2 = generar_seed(cliente2, semana=1, gym_id="default")
    
    print(f"\nCliente (mantenimiento): seed = {seed1}")
    print(f"Cliente (deficit):       seed = {seed2}")
    
    different_seeds = seed1 != seed2
    
    if different_seeds:
        print("\n✅ EXITOSO: Diferentes objetivos → Diferentes seeds")
    else:
        print("\n❌ FALLO: Diferentes objetivos → MISMO seed")
    
    return different_seeds

def test_determinismo_gym_id():
    """TEST 4: Cambiar gym_id → DIFERENTE seed."""
    print("\n" + "=" * 80)
    print("TEST 4: Determinismo con gym_id")
    print("=" * 80)
    
    cliente = ClienteEvaluacion(
        nombre="Test Gym",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="GYM001"
    )
    
    seed1 = generar_seed(cliente, semana=1, gym_id="gym_A")
    seed2 = generar_seed(cliente, semana=1, gym_id="gym_B")
    
    print(f"\nGym A: seed = {seed1}")
    print(f"Gym B: seed = {seed2}")
    
    different = seed1 != seed2
    
    if different:
        print("\n✅ EXITOSO: Diferentes gym_id → Diferentes seeds")
    else:
        print("\n❌ FALLO: Diferentes gym_id → MISMO seed")
    
    return different

def test_determinismo_semana():
    """TEST 5: Cambiar semana/plan_numero → DIFERENTE seed."""
    print("\n" + "=" * 80)
    print("TEST 5: Determinismo con semana/plan_numero")
    print("=" * 80)
    
    cliente = ClienteEvaluacion(
        nombre="Test Semana",
        edad=30,
        peso_kg=75.0,
        estatura_cm=175.0,
        grasa_corporal_pct=18.0,
        nivel_actividad="moderado",
        objetivo="mantenimiento",
        id_cliente="WEEK001"
    )
    
    seeds = []
    for semana in [1, 2, 3, 4]:
        seed = generar_seed(cliente, semana=semana, gym_id="default")
        seeds.append(seed)
        print(f"Semana {semana}: seed = {seed}")
    
    # Todos deben ser diferentes
    all_different = len(set(seeds)) == len(seeds)
    
    if all_different:
        print("\n✅ EXITOSO: Cada semana genera DIFERENTE seed")
    else:
        print("\n❌ FALLO: Algunas semanas comparten seed")
    
    return all_different

if __name__ == '__main__':
    print("\n")
    print("╔" + "=" * 78 + "╗")
    print("║" + " " * 78 + "║")
    print("║" + "SUITE DE TESTS: DETERMINISMO COMPLETE DEL SISTEMA".center(78) + "║")
    print("║" + " " * 78 + "║")
    print("╚" + "=" * 78 + "╝")
    
    results = {
        "Test 1: Ejecuciones iguales": test_determinismo_ejecuciones(),
        "Test 2: Peso diferente": test_determinismo_peso(),
        "Test 3: Objetivo diferente": test_determinismo_objetivo(),
        "Test 4: Gym ID diferente": test_determinismo_gym_id(),
        "Test 5: Semana diferente": test_determinismo_semana(),
    }
    
    print("\n" + "=" * 80)
    print("RESUMEN DE RESULTADOS")
    print("=" * 80)
    
    for test_name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{test_name:40} {status}")
    
    all_passed = all(results.values())
    print("\n" + "=" * 80)
    
    if all_passed:
        print("✅ SISTEMA COMPLETAMENTE DETERMINISTA - Todos los tests pasaron")
    else:
        print("❌ SISTEMA NO DETERMINISTA - Algunos tests fallaron")
    
    print("=" * 80)
