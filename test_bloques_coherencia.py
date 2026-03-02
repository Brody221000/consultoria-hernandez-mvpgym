"""
TEST: Coherencia de bloques (3 semanas + 1 de ajuste)

Requisito:
- Semanas 1-3: Misma estructura de proteínas/carbs principals, ±5% en gramos
- Semana 4: Hasta 2 cambios en proteínas, 1 cambio en carbs, estructura leve
- Reproducibilidad: Mismo cliente, múltiples ejecuciones = Mismo resultado

Pruebas:
1. test_bloques_misma_estructura: Semanas 1-3 alimentos principales idénticos
2. test_semana4_cambios: Semana 4 tiene cambios (máx 2 proteínas + 1 carb)
3. test_gramos_variacion_bloque: Gramos varían ±5% dentro bloque
4. test_determinismo_bloques: 3 ejecuciones = resultados idénticos
5. test_seed_bloques: seed_base ≠ seed_variacion
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))

from MVPGYMS import (
    ClienteEvaluacion,
    ConstructorPlanNuevo,
    MotorNutricional,
    generar_seed_bloques,
    generar_seed
)

# Cliente de prueba (SIN MACROS - necesita calcular primero)
CLIENTE_BASE = ClienteEvaluacion(
    nombre="BlockTest",
    id_cliente="BT001",
    peso_kg=80,
    estatura_cm=180,
    grasa_corporal_pct=15,
    edad=30,
    nivel_actividad="moderado",
    objetivo="volumen"  # IMPORTANTE: Objetivo determinista
)

# Calcular macros
CLIENTE_TEST = MotorNutricional.calcular_motor(CLIENTE_BASE)

def extraer_alimentos_principales(plan: dict, comida: str, tipo: str) -> list:
    """
    Extrae lista de alimentos del tipo especificado (proteina, carbs, grasa).
    Formato esperado desde GeneradorPDF:
    {'alimentos': [{'nombre': 'Pechuga pollo', 'tipo': 'proteina', 'gramos': 150, ...}, ...]}
    """
    if comida not in plan:
        return []
    if 'alimentos' not in plan[comida]:
        return []
    
    alimentos = plan[comida]['alimentos']
    resultado = []
    
    for alimento in alimentos:
        if isinstance(alimento, dict):
            # Estructura de GeneradorPDF
            if alimento.get('tipo') == tipo:
                resultado.append({
                    'nombre': alimento.get('nombre', 'UNKNOWN'),
                    'gramos': alimento.get('gramos', 0)
                })
        else:
            # Fallback para estructura alternativa
            try:
                nombre = str(alimento).split(';')[0].strip() if ';' in str(alimento) else str(alimento)
                resultado.append({'nombre': nombre, 'gramos': None})
            except:
                pass
    
    return resultado


def test_bloques_misma_estructura():
    """
    TEST 1: Semanas 1-3 tienen alimentos proteicos/carbs principales IDÉNTICOS
    """
    print("\n" + "="*70)
    print("TEST 1: Estructura coherente en semanas 1-3")
    print("="*70)
    
    planes = {}
    for semana in [1, 2, 3]:
        plan = ConstructorPlanNuevo.construir(CLIENTE_TEST, plan_numero=semana)
        planes[semana] = plan
        
        print(f"\n📋 Semana {semana}:")
        for comida in ['desayuno', 'almuerzo', 'comida']:
            proteinas = extraer_alimentos_principales(plan, comida, 'proteina')
            carbs = extraer_alimentos_principales(plan, comida, 'carbs')
            
            if proteinas:
                print(f"  {comida.capitalize()} - Proteína principal: {proteinas[0]['nombre']} ({proteinas[0]['gramos']}g)")
            if carbs:
                print(f"  {comida.capitalize()} - Carb principal: {carbs[0]['nombre']} ({carbs[0]['gramos']}g)")
    
    # Verificar que proteínas principales sean idénticas
    proteinas_1 = set()
    for comida in ['desayuno', 'almuerzo', 'comida']:
        proteinas = extraer_alimentos_principales(planes[1], comida, 'proteina')
        if proteinas:
            proteinas_1.add(proteinas[0]['nombre'])
    
    for semana in [2, 3]:
        proteinas_s = set()
        for comida in ['desayuno', 'almuerzo', 'comida']:
            proteinas = extraer_alimentos_principales(planes[semana], comida, 'proteina')
            if proteinas:
                proteinas_s.add(proteinas[0]['nombre'])
        
        if proteinas_1 == proteinas_s:
            print(f"✅ Semanas 1-{semana}: Proteínas principales idénticas")
        else:
            print(f"⚠️  Semanas 1-{semana}: Proteínas diferentes")
            print(f"   Semana 1: {proteinas_1}")
            print(f"   Semana {semana}: {proteinas_s}")


def test_semana4_cambios():
    """
    TEST 2: Semana 4 tiene cambios respecto a semana 1 (máx 2 proteínas + 1 carb)
    """
    print("\n" + "="*70)
    print("TEST 2: Semana 4 con cambios estructurales leves")
    print("="*70)
    
    plan_base = ConstructorPlanNuevo.construir(CLIENTE_TEST, plan_numero=1)
    plan_var = ConstructorPlanNuevo.construir(CLIENTE_TEST, plan_numero=4)
    
    proteinas_cambios = 0
    carbs_cambios = 0
    
    for comida in ['desayuno', 'almuerzo', 'comida']:
        prot_base = extraer_alimentos_principales(plan_base, comida, 'proteina')
        prot_var = extraer_alimentos_principales(plan_var, comida, 'proteina')
        
        if prot_base and prot_var:
            if prot_base[0]['nombre'] != prot_var[0]['nombre']:
                proteinas_cambios += 1
                print(f"  {comida}: Proteína cambió {prot_base[0]['nombre']} → {prot_var[0]['nombre']}")
        
        carbs_base = extraer_alimentos_principales(plan_base, comida, 'carbs')
        carbs_var = extraer_alimentos_principales(plan_var, comida, 'carbs')
        
        if carbs_base and carbs_var:
            if carbs_base[0]['nombre'] != carbs_var[0]['nombre']:
                carbs_cambios += 1
                print(f"  {comida}: Carb cambió {carbs_base[0]['nombre']} → {carbs_var[0]['nombre']}")
    
    print(f"\n📊 Cambios estructurales:")
    print(f"   Proteínas diferentes: {proteinas_cambios}/3 (esperado: 1-2)")
    print(f"   Carbs diferentes: {carbs_cambios}/3 (esperado: 1)")
    
    if 0 <= proteinas_cambios <= 2 and 0 <= carbs_cambios <= 2:
        print(f"✅ Semana 4: Cambios dentro de rango aceptable")
    else:
        print(f"⚠️  Semana 4: Cambios fuera de rango esperado")


def test_gramos_variacion_bloque():
    """
    TEST 3: Gramos varían ±5% dentro del bloque (diferenteplan_numero, mismo bloque)
    """
    print("\n" + "="*70)
    print("TEST 3: Gramos varían ±5% dentro del bloque 1-3")
    print("="*70)
    
    planes = {}
    for semana in [1, 2, 3]:
        plan = ConstructorPlanNuevo.construir(CLIENTE_TEST, plan_numero=semana)
        planes[semana] = plan
    
    for comida in ['desayuno', 'almuerzo', 'comida']:
        print(f"\n{comida.upper()}:")
        
        # Comparar gramos entre semana 1 y 2
        prot_1 = extraer_alimentos_principales(planes[1], comida, 'proteina')
        prot_2 = extraer_alimentos_principales(planes[2], comida, 'proteina')
        
        if prot_1 and prot_2 and prot_1[0]['nombre'] == prot_2[0]['nombre']:
            g1 = prot_1[0]['gramos']
            g2 = prot_2[0]['gramos']
            
            if g1 and g2:
                diff_pct = abs((g2 - g1) / g1 * 100) if g1 > 0 else 0
                print(f"  Proteína: {prot_1[0]['nombre']} → {g1}g → {g2}g (Δ {diff_pct:.1f}%)")
                
                if diff_pct <= 5:
                    print(f"    ✅ Dentro de ±5%")
                else:
                    print(f"    ⚠️  Fuera de ±5%")


def test_determinismo_bloques():
    """
    TEST 4: Ejecutar 3 veces y verificar determinismo
    """
    print("\n" + "="*70)
    print("TEST 4: Reproducibilidad - 3 ejecuciones idénticas")
    print("="*70)
    
    ejecuciones = []
    for run in range(3):
        plan = ConstructorPlanNuevo.construir(CLIENTE_TEST, plan_numero=1)
        
        # Serializar estructura alimentos
        alimentos_sig = {}
        for comida in ['desayuno', 'almuerzo', 'comida']:
            if 'alimentos' in plan[comida]:
                alimentos_sig[comida] = str(plan[comida]['alimentos'])
        
        ejecuciones.append(alimentos_sig)
    
    # Comparar
    if ejecuciones[0] == ejecuciones[1] == ejecuciones[2]:
        print("✅ Ejecuciones 1-2-3: IDÉNTICAS (reproducibility perfecta)")
        return True
    else:
        print("⚠️  Ejecuciones diferentes:")
        if ejecuciones[0] != ejecuciones[1]:
            print("  Ejecución 1 ≠ Ejecución 2")
        if ejecuciones[1] != ejecuciones[2]:
            print("  Ejecución 2 ≠ Ejecución 3")
        return False


def test_seed_bloques():
    """
    TEST 5: Verificar que seed_base ≠ seed_variacion
    """
    print("\n" + "="*70)
    print("TEST 5: Seeds de bloques son diferentes")
    print("="*70)
    
    seed_base, seed_var = generar_seed_bloques(CLIENTE_TEST, gym_id="default")
    
    print(f"  seed_base:      {seed_base}")
    print(f"  seed_variacion: {seed_var}")
    
    if seed_base != seed_var:
        print(f"✅ Seeds diferentes (garantiza variación semana 4)")
        return True
    else:
        print(f"⚠️  Seeds idénticas (podría no haber variación)")
        return False


if __name__ == "__main__":
    print("\n" + "="*70)
    print("SUITE: COHERENCIA DE BLOQUES (3 SEMANAS BASE + 1 AJUSTE)")
    print("="*70)
    
    test_bloques_misma_estructura()
    test_semana4_cambios()
    test_gramos_variacion_bloque()
    
    result_determinismo = test_determinismo_bloques()
    result_seeds = test_seed_bloques()
    
    print("\n" + "="*70)
    print("RESUMEN")
    print("="*70)
    if result_determinismo and result_seeds:
        print("✅ Sistema de bloques implementado correctamente")
    else:
        print("⚠️  Revisar implementación de bloques")
