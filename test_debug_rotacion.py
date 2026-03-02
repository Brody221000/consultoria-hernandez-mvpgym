"""
Test de DEBUG para verificar que la rotación de alimentos es completamente determinista.
"""

import sys
import os

base_dir = os.path.dirname(__file__)
sys.path.insert(0, base_dir)

import MVPGYMS

# Test de seed generation
print("=" * 80)
print("TEST: Verificar generacion de seeds (DETERMINISTA)")
print("=" * 80 + "\n")

# Crear cliente de prueba
cliente = MVPGYMS.ClienteEvaluacion(
    nombre="Juan Pérez",
    edad=30,
    peso_kg=75.0,
    estatura_cm=175.0,
    grasa_corporal_pct=18.0,
    nivel_actividad="moderado",
    objetivo="mantenimiento",
    id_cliente="TEST001"  # Fijo para reproducibilidad
)

print(f"Cliente: {cliente.nombre} | ID: {cliente.id_cliente} | Peso: {cliente.peso_kg}kg | Grasa: {cliente.grasa_corporal_pct}%\n")

for plan_num in [1, 2, 3, 4]:
    seed = MVPGYMS.generar_seed(
        cliente,
        semana=plan_num,
        gym_id="default"
    )
    print(f"Plan #{plan_num}: seed = {seed}")

print("\n" + "=" * 80)
print("TEST: Verificar rotacion de lista (DETERMINISTA)")
print("=" * 80 + "\n")

lista_proteinas = ['pechuga_de_pollo', 'salmon', 'pescado_blanco', 'carne_magra_res']

print(f"Lista original: {lista_proteinas}\n")

for plan_num in [1, 2, 3, 4]:
    seed = MVPGYMS.generar_seed(
        cliente,
        semana=plan_num,
        gym_id="default"
    )
    
    rotada = MVPGYMS.obtener_lista_rotada(
        lista=lista_proteinas,
        seed=seed,
        meal_idx=0,  # desayuno
        plan_numero=plan_num
    )
    
    print(f"Plan #{plan_num}: {rotada}")
