"""
MVP GYMS - Sistema de Evaluación de Clientes para Gimnasios
Módulo de Input: Captura, validación y normalización de datos de clientes.
"""

# ============================================================================
# SETUP INICIAL
# ============================================================================

import os
import sys

# Crear carpetas si no existen (ANTES de todo)
os.makedirs('planes', exist_ok=True)
os.makedirs('datos', exist_ok=True)
os.makedirs('registros', exist_ok=True)

print("✅ Carpetas verificadas/creadas\n")

# ============================================================================
# IMPORTS
# ============================================================================

from dataclasses import dataclass, field
from datetime import datetime
import uuid
import re
import json

# 🆕 IMPORTAR BASE DE ALIMENTOS DESDE ARCHIVO SEPARADO
from src.alimentos_base import (
    ALIMENTOS_BASE, 
    LIMITES_ALIMENTOS, 
    CATEGORIAS, 
    REGLAS_PENALIZACION, 
    ROTACIONES
)

from src.generador_pdf import GeneradorPDF
from src.gestor_bd import GestorClientesBD

# ============================================================================
# RESTO DEL CÓDIGO
# ============================================================================

# ✅ YA VIENE DE src/alimentos_base.py - NO DUPLICAR AQUÍ
# Los datos de alimentos están centralizados en src/alimentos_base.py

print("✅ Todos los imports cargados correctamente")
print(f"   - ALIMENTOS_BASE: {len(ALIMENTOS_BASE)} foods")
print(f"   - LIMITES_ALIMENTOS: {len(LIMITES_ALIMENTOS)} limits")
print(f"   - CATEGORIAS: {list(CATEGORIAS.keys())}")
print(f"   - REGLAS_PENALIZACION: {len(REGLAS_PENALIZACION)} rules")
print(f"   - ROTACIONES: {list(ROTACIONES.keys())}")
print()
