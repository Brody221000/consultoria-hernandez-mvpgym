#!/usr/bin/env python3
"""
Test: Demostrar estrategias de cierre energético.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MVPGYMS import ClienteEvaluacion, MotorNutricional, ConstructorPlanNuevo

# ============================================================================
# TEST: Estrategias de cierre energético
# ============================================================================

def test_estrategias_cierre_energetico():
    """Valida que las estrategias de cierre energético están siendo usadas."""
    
    cliente = ClienteEvaluacion(
        nombre="Test Cierre Energético",
        edad=30,
        peso_kg=75,
        estatura_cm=175,
        grasa_corporal_pct=18,
        nivel_actividad="moderado",
        objetivo="mantenimiento"
    )
    
    cliente = MotorNutricional.calcular_motor(cliente)
    
    print("=" * 80)
    print("TEST: Cierre Energético con Reintentos")
    print("=" * 80)
    print(f"Cliente: {cliente.nombre}")
    print(f"Objetivo total: {cliente.kcal_objetivo:.0f} kcal")
    print()
    
    # Generar 5 planes
    for plan_num in range(1, 6):
        print(f"\nPlan #{plan_num}:")
        print("-" * 80)
        
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=plan_num)
        
        # Analizar cada comida
        comidas_nombres = ['desayuno', 'almuerzo', 'comida', 'cena']
        
        for idx, nombre_comida in enumerate(comidas_nombres):
            comida_data = plan.get(nombre_comida, {})
            kcal_objetivo = comida_data.get('kcal_objetivo', 0)
            kcal_real = comida_data.get('kcal_real', 0)
            desviacion = comida_data.get('desviacion_pct', 0)
            alimentos = comida_data.get('alimentos', {})
            
            # Determinar qué estrategia se usó (inferencia simple)
            num_alimentos = len(alimentos)
            tiene_proteina = any(a in alimentos for a in ['pechuga_de_pollo', 'carne_magra_res', 'salmon', 'pescado_blanco'])
            num_carbs = len([a for a in alimentos if a in ['arroz_blanco', 'papa', 'pan_integral', 'avena', 'tortilla_maiz', 'frijoles']])
            num_grasas = len([a for a in alimentos if a in ['aguacate', 'nueces', 'almendras', 'aceite_de_oliva', 'mantequilla_mani']])
            
            estrategia = "?"
            if desviacion <= 3:
                estrategia = "BASE" if num_alimentos <= 4 else "E2/E3"
            elif desviacion <= 5:
                estrategia = "E1"
            elif desviacion <= 8:
                estrategia = "E4"
            
            estado = "OK" if desviacion <= 5 else "FALLBACK" if desviacion <= 8 else "ERROR"
            
            print(f"  {nombre_comida:12}: {kcal_real:7.0f} / {kcal_objetivo:7.0f} kcal | "
                  f"Desv: {desviacion:5.1f}% [{estado:8}] | "
                  f"Alimentos: {num_alimentos} (P:{int(tiene_proteina)} C:{num_carbs} G:{num_grasas})")
    
    print()
    print("=" * 80)
    print("Leyenda de Estrategias:")
    print("  BASE: Cierre sin reintentos (< 3% desviación)")
    print("  E1  : Ajuste proteína +/-20% (3-5% desviación)")
    print("  E2/E3: Agregar segundo carb/grasa (3-5% desviación)")
    print("  E4  : Fallback con tolerancia 8% (5-8% desviación)")
    print("=" * 80)

if __name__ == '__main__':
    test_estrategias_cierre_energetico()
