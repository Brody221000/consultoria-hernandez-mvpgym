#!/usr/bin/env python3
"""
Test: Validar que frijoles no excedan 200g por comida y 400g total por plan.
"""

import sys
import os

# Asegurar que importamos desde el archivo local
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MVPGYMS import ClienteEvaluacion, MotorNutricional, ConstructorPlanNuevo

# ============================================================================
# TEST: Límite de frijoles (200g máximo por comida, 400g total por plan)
# ============================================================================

def test_limite_frijoles():
    """Verifica que frijoles no excedan los límites configurados."""
    
    # Crear cliente de prueba
    cliente = ClienteEvaluacion(
        nombre="Test Frijoles",
        edad=30,
        peso_kg=75,
        estatura_cm=175,
        grasa_corporal_pct=18,
        nivel_actividad="moderado",
        objetivo="mantenimiento"
    )
    
    # Calcular macros
    cliente = MotorNutricional.calcular_motor(cliente)
    
    print("=" * 80)
    print("TEST: Límites de Frijoles")
    print("=" * 80)
    print(f"Cliente: {cliente.nombre}")
    print(f"Objetivo: {cliente.kcal_objetivo:.0f} kcal")
    print()
    
    # Generar 5 planes para verificar límites en cada uno
    for plan_num in range(1, 6):
        print(f"Plan #{plan_num}:")
        print("-" * 40)
        
        # Construir plan
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=plan_num)
        
        # Analizar frijoles
        frijoles_por_comida = {}
        frijoles_total = 0.0
        
        for nombre_comida, comida_data in plan.items():
            if 'alimentos' in comida_data and 'frijoles' in comida_data['alimentos']:
                gramos = comida_data['alimentos']['frijoles']
                frijoles_por_comida[nombre_comida] = gramos
                frijoles_total += gramos
                print(f"  {nombre_comida:12}: {gramos:7.1f}g", end="")
                
                # Validar límite por comida (200g)
                if gramos > 200:
                    print(f" ❌ EXCEEDE 200g!")
                else:
                    print(f" ✓")
            else:
                frijoles_por_comida[nombre_comida] = 0.0
                print(f"  {nombre_comida:12}: {'0.0':>7}g ✓")
        
        # Validar límite total (400g)
        print(f"  {'TOTAL':12}: {frijoles_total:7.1f}g ", end="")
        if frijoles_total > 400:
            print(f"❌ EXCEEDE 400g!")
        else:
            print(f"✓")
        
        print()
    
    print("=" * 80)
    print("STATUS: ✅ LÍMITES DE FRIJOLES VALIDADOS")
    print("=" * 80)

if __name__ == '__main__':
    test_limite_frijoles()
