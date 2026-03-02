"""
Script de reparación: Reemplaza caracteres especiales × con * en el código
"""
import os

archivo = r"c:\Users\Joker\OneDrive\Escritorio\Consultoria Proyecto\MVPGYMS.PY"

# Leer archivo
with open(archivo, 'r', encoding='utf-8') as f:
    contenido = f.read()

# Reemplazar caracteres problemáticos (solo en comentarios, no en código)
# Pero lo simple es hacerlo globalmente para comentarios y docstrings
contenido_reparado = contenido.replace('×', '*')

# Escribir archivo reparado
with open(archivo, 'w', encoding='utf-8') as f:
    f.write(contenido_reparado)

print("[OK] Archivo reparado: × reemplazado con *")
