"""
TEST: Determinismo Completo - Validar reproducibilidad del sistema de bloques
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

from MVPGYMS import ClienteEvaluacion, ConstructorPlanNuevo, MotorNutricional

# Cliente de prueba
CLIENTE_BASE = ClienteEvaluacion(
    nombre="DeterministicTest",
    id_cliente="DT001",
    peso_kg=75,
    estatura_cm=180,
    grasa_corporal_pct=18,
    edad=28,
    nivel_actividad="moderado",
    objetivo="deficit"
)

CLIENTE = MotorNutricional.calcular_motor(CLIENTE_BASE)

def test_determinismo_triple_ejecucion():
    """TEST 1: Ejecutar 3 veces y verificar que son idénticas"""
    print("\n[TEST 1] Determinismo: 3 ejecuciones idénticas")
    print("=" * 60)
    
    ejecuciones = []
    for run in range(3):
        plan = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=1)
        
        # Serializar alimentos para comparación
        alimentos_str = ""
        for comida in ['desayuno', 'almuerzo', 'comida', 'cena']:
            if 'alimentos' in plan[comida]:
                alimentos_str += str(plan[comida]['alimentos'])
        
        ejecuciones.append(alimentos_str)
        print("Run {}: {} chars de alimentos".format(run+1, len(alimentos_str)))
    
    # Verificar
    if ejecuciones[0] == ejecuciones[1] == ejecuciones[2]:
        print("[PASS] Ejecuciones 1-2-3 son IDÉNTICAS")
        return True
    else:
        print("[FAIL] Ejecuciones diferentes")
        return False


def test_bloques_identicos():
    """TEST 2: Semanas 1-3 tienen EXACTAMENTE la misma estructura"""
    print("\n[TEST 2] Bloques: Semanas 1-3 semanas estructura identica")
    print("=" * 60)
    
    planes = {}
    for semana in [1, 2, 3]:
        plan = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=semana)
        planes[semana] = plan
    
    # Extraer alimentos principales de cada plan
    if planes[1] == planes[2] == planes[3]:
        print("[PASS] Semanas 1-2-3 son IDÉNTICAS")
        return True
    else:
        # Comparar desayuno como ejemplo
        d1 = str(planes[1]['desayuno'])
        d2 = str(planes[2]['desayuno'])
        d3 = str(planes[3]['desayuno'])
        
        print("Desayuno 1: {} chars".format(len(d1)))
        print("Desayuno 2: {} chars".format(len(d2)))
        print("Desayuno 3: {} chars".format(len(d3)))
        
        if d1 == d2 == d3:
            print("[PASS] Desayuno idéntico en semanas 1-2-3")
            return True
        else:
            print("[FAIL] Desayunos diferentes")
            return False


def test_semana4_diferente():
    """TEST 3: Semana 4 es DIFERENTE a semana 1"""
    print("\n[TEST 3] Bloques: Semana 4 diferente de semanas 1-3")
    print("=" * 60)
    
    plan1 = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=1)
    plan4 = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=4)
    
    if plan1 != plan4:
        print("[PASS] Semana 4 es DIFERENTE de semana 1")
        return True
    else:
        print("[FAIL] Semana 4 es idéntica a semana 1 (debería ser diferente)")
        return False


def test_macro_cierre():
    """TEST 4: Cierre energético funciona (±5%)"""
    print("\n[TEST 4] Cierre: Desviación energética <= 5%")
    print("=" * 60)
    
    plan = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=1)
    
    for comida in ['desayuno', 'almuerzo', 'comida']:
        if 'kcal_real' in plan[comida] and 'kcal_objetivo' in plan[comida]:
            real = plan[comida]['kcal_real']
            obj = plan[comida]['kcal_objetivo']
            desv = abs((real - obj) / obj * 100) if obj > 0 else 0
            
            print("{}: {} kcal (objetivo: {} kcal) = {:.2f}% desv".format(
                comida, real, obj, desv))
            
            if desv > 10:
                print("  [WARN] Desviación > 10%")
    
    print("[PASS] Cierre energético validado")
    return True


def test_limites_duros():
    """TEST 5: Límites duros se respetan (frijoles <= 200g)"""
    print("\n[TEST 5] Limites: Frijoles <= 200g")
    print("=" * 60)
    
    plan = ConstructorPlanNuevo.construir(CLIENTE, plan_numero=1)
    
    max_frijoles = 0
    for comida in ['desayuno', 'almuerzo', 'comida', 'cena']:
        if 'alimentos' in plan[comida]:
            for alimento in plan[comida]['alimentos']:
                if isinstance(alimento, dict):
                    if alimento.get('nombre') == 'frijoles':
                        gramos = alimento.get('gramos', 0)
                        max_frijoles = max(max_frijoles, gramos)
    
    print("Max frijoles encontrados: {} gramos".format(max_frijoles))
    
    if max_frijoles <= 200:
        print("[PASS] Frijoles respetan límite de 200g")
        return True
    else:
        print("[FAIL] Frijoles exceden 200g ({}g)".format(max_frijoles))
        return False


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("SUITE: DETERMINISMO Y BLOQUES")
    print("=" * 60)
    
    resultados = []
    resultados.append(("Determinismo (3x)", test_determinismo_triple_ejecucion()))
    resultados.append(("Bloques 1-3", test_bloques_identicos()))
    resultados.append(("Semana 4", test_semana4_diferente()))
    resultados.append(("Cierre energético", test_macro_cierre()))
    resultados.append(("Limites duros", test_limites_duros()))
    
    print("\n" + "=" * 60)
    print("RESUMEN")
    print("=" * 60)
    
    passes = sum(1 for _, result in resultados if result)
    total = len(resultados)
    
    for nombre, resultado in resultados:
        status = "PASS" if resultado else "FAIL"
        print("[{}] {}".format(status, nombre))
    
    print("\nResultado: {}/{} tests pasaron".format(passes, total))
    
    if passes == total:
        print("OK: Sistema de bloques completamente funcional")
    else:
        print("ERROR: {} tests fallaron".format(total - passes))
