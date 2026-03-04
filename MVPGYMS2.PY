"""
MVP GYMS - Sistema de Evaluación de Clientes para Gimnasios
Módulo de Input: Captura, validación y normalización de datos de clientes.
"""

from dataclasses import dataclass, field
from datetime import datetime
import os
import uuid
import re
import sys
import random
import hashlib
import glob
import json
import threading
import webbrowser
import urllib.parse

# Imports para generación de PDFs
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader

# Import para GUI CustomTkinter
try:
    import customtkinter as ctk
    from tkinter import messagebox, Canvas
    from PIL import Image, ImageTk, ImageEnhance
    GUI_DISPONIBLE = True
except ImportError:
    GUI_DISPONIBLE = False

# Configuración de ruta base para portabilidad
# Detectar si está ejecutándose como .exe (PyInstaller) o como script normal
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

from src.gestor_bd import GestorClientesBD
from src.alimentos_base import ALIMENTOS_BASE, LIMITES_ALIMENTOS, CATEGORIAS, REGLAS_PENALIZACION, ROTACIONES, EQUIVALENCIAS_PRACTICAS
from src.gestor_rotacion import GestorRotacionAlimentos

# ============================================================================
# #1 SETUP: Configuración global y diccionarios
# ============================================================================

FACTORES_ACTIVIDAD = {
    'nula': 1.2,
    'leve': 1.375,
    'moderada': 1.55,
    'intensa': 1.725,
}

OBJETIVOS_VALIDOS = {'deficit', 'mantenimiento', 'superavit'}

NIVELES_ACTIVIDAD = {'nula', 'leve', 'moderada', 'intensa'}

# Modo estricto: Si True, desviación > 5% invalida el plan; si False, solo warning
MODO_ESTRICTO = True

# ============================================================================
# 🏗️ ARQUITECTURA DE 4 CAPAS: CONTRATOS ESTRICTOS
# ============================================================================
# CAPA 1: MotorNutricional
#   INPUT: ClienteEvaluacion con datos básicos
#   OUTPUT: ClienteEvaluacion con masa_magra, tmb, get_total, kcal_objetivo, macros
#   CONTRATO: Nunca toca ajustes, solo cálculos base
#
# CAPA 2: AjusteCaloricoMensual
#   INPUT: kcal_objetivo_base, peso_actual, objetivo, plan_anterior
#   OUTPUT: tuple(kcal_objetivo_final, ajuste_aplicado: bool)
#   CONTRATO: Solo retorna kcal ajustado o sin ajustar. Nunca toca macros.
#   CRÍTICO: Aplicar ANTES de distribuir comidas
#
# CAPA 3: DistribuidorComidas + ConstructorMealStructure
#   INPUT: kcal_objetivo_final, proteina_g, grasa_g, carbs_g
#   OUTPUT: dict de comidas con estructura CONTRATO:
#     {
#       "desayuno": { 
#         "kcal_objetivo": float,          ← OBLIGATORIO
#         "macros_objetivo": dict,
#         "alimentos": dict,
#         "kcal_real": float,              ← OBLIGATORIO
#         "desviacion_pct": float          ← OBLIGATORIO
#       },
#       ...
#     }
#   CRÍTICO: NUNCA omitir "kcal_objetivo" en ninguna comida
#
# CAPA 4: ConstructorPlanNuevo
#   INPUT: ClienteEvaluacion + plan_numero
#   OUTPUT: plan dict con estructura contractual + metadata
#   RESPONSABILIDAD: Orquestar capas 1-3 en orden correcto
#   CRÍTICO: Llamar a capas en orden: Motor → Ajuste → Distribuidor → Constructor
#
# ============================================================================
# VALIDADORES DE CONTRATO A NIVEL DE CAPA
# ============================================================================

class MealStructureContract:
    """Contrato obligatorio para la estructura de una comida."""
    
    REQUIRED_KEYS = {'kcal_objetivo', 'macros_objetivo', 'alimentos', 'kcal_real', 'desviacion_pct'}
    REQUIRED_MACROS_KEYS = {'proteina', 'carbs', 'grasa'}
    
    @classmethod
    def validar(cls, comida: dict, nombre_comida: str) -> tuple[bool, list[str]]:
        """
        Valida que una comida cumpla el contrato.
        
        Args:
            comida: dict de la comida
            nombre_comida: nombre para errores ('desayuno', 'almuerzo', etc)
            
        Returns:
            (es_válida, lista_de_errores)
        """
        errores = []
        
        # Verificar que sea dict
        if not isinstance(comida, dict):
            return False, [f"[FAIL] CONTRATO: {nombre_comida} debe ser dict, es {type(comida)}"]
        
        # Verificar keys obligatorias
        keys_faltantes = cls.REQUIRED_KEYS - set(comida.keys())
        if keys_faltantes:
            errores.append(f"[FAIL] CONTRATO: {nombre_comida} falta keys: {keys_faltantes}")
        
        # Verificar kcal_objetivo existe y es número
        if 'kcal_objetivo' not in comida:
            errores.append(f"[FAIL] CRITICO: {nombre_comida} DEBE tener 'kcal_objetivo'")
        elif not isinstance(comida['kcal_objetivo'], (int, float)):
            errores.append(f"[FAIL] CONTRATO: {nombre_comida}['kcal_objetivo'] debe ser float, es {type(comida['kcal_objetivo'])}")
        elif comida['kcal_objetivo'] <= 0:
            errores.append(f"[FAIL] CONTRATO: {nombre_comida}['kcal_objetivo'] debe ser > 0, es {comida['kcal_objetivo']}")
        
        # Verificar kcal_real existe y es número
        if 'kcal_real' not in comida:
            errores.append(f"[FAIL] CRITICO: {nombre_comida} DEBE tener 'kcal_real'")
        elif not isinstance(comida['kcal_real'], (int, float)):
            errores.append(f"[FAIL] CONTRATO: {nombre_comida}['kcal_real'] debe ser float, es {type(comida['kcal_real'])}")
        
        # Verificar desviacion_pct existe
        if 'desviacion_pct' not in comida:
            errores.append(f"[FAIL] CRITICO: {nombre_comida} DEBE tener 'desviacion_pct'")
        elif isinstance(comida['desviacion_pct'], (int, float)):
            if comida['desviacion_pct'] > 5.0:
                if MODO_ESTRICTO:
                    errores.append(f"[FAIL] ENERGIA: {nombre_comida} desviacion {comida['desviacion_pct']:.2f}% > 5% (maximo permitido)")
                else:
                    errores.append(f"!ALERTA: {nombre_comida} desviacion {comida['desviacion_pct']:.2f}% > 5% (maximo permitido)")
        
        # Verificar macros_objetivo
        if 'macros_objetivo' not in comida:
            errores.append(f"[FAIL] CONTRATO: {nombre_comida} falta 'macros_objetivo'")
        elif isinstance(comida['macros_objetivo'], dict):
            macros_faltantes = cls.REQUIRED_MACROS_KEYS - set(comida['macros_objetivo'].keys())
            if macros_faltantes:
                errores.append(f"[FAIL] CONTRATO: {nombre_comida}['macros_objetivo'] falta keys: {macros_faltantes}")
        
        # Verificar alimentos
        if 'alimentos' not in comida:
            errores.append(f"[FAIL] CONTRATO: {nombre_comida} falta 'alimentos'")
        elif not isinstance(comida['alimentos'], dict):
            errores.append(f"[FAIL] CONTRATO: {nombre_comida}['alimentos'] debe ser dict, es {type(comida['alimentos'])}")
        
        return len(errores) == 0, errores
    
    @classmethod
    def validar_plan_completo(cls, plan: dict) -> tuple[bool, list[str]]:
        """Valida todas las comidas del plan."""
        errores = []
        comidas_requeridas = {'desayuno', 'almuerzo', 'comida', 'cena'}
        hay_error_critico = False
        
        for comida_nombre in comidas_requeridas:
            if comida_nombre not in plan:
                errores.append(f"[FAIL] CRITICO: Plan falta comida '{comida_nombre}'")
                hay_error_critico = True
            else:
                es_valida, errs_comida = cls.validar(plan[comida_nombre], comida_nombre)
                errores.extend(errs_comida)
                # En MODO_ESTRICTO, desviación > 5% es error crítico
                if MODO_ESTRICTO and not es_valida:
                    hay_error_critico = True
        
        # Verificar metadata
        if 'metadata_mes_anterior' not in plan:
            errores.append("!ALERTA: Plan falta 'metadata_mes_anterior'")
        
        # En MODO_ESTRICTO, cualquier error [FAIL] invalida el plan
        if MODO_ESTRICTO:
            errores_criticos = [e for e in errores if e.startswith('[FAIL]')]
            return len(errores_criticos) == 0, errores
        
        return len(errores) == 0, errores


# ============================================================================
# HORARIOS DE COMIDAS RECOMENDADOS (con flexibilidad ±30-120 min)
# ============================================================================

HORARIOS_COMIDAS = {
    'desayuno': {
        'hora_ideal': '07:00',
        'rango': '07:00 - 08:30',
        'contexto': 'primera cosa en la mañana',
        'flexibilidad': '±1-2 horas'
    },
    'almuerzo': {
        'hora_ideal': '12:30',
        'rango': '12:30 - 13:30',
        'contexto': 'media mañana/mediodía',
        'flexibilidad': '±30-60 min'
    },
    'comida': {
        'hora_ideal': '15:00',
        'rango': '15:00 - 16:00',
        'contexto': 'post-entreno (si aplica)',
        'flexibilidad': '±30-60 min'
    },
    'cena': {
        'hora_ideal': '19:30',
        'rango': '19:30 - 20:30',
        'contexto': 'última comida del día (2-3h antes de dormir)',
        'flexibilidad': '±30-60 min'
    }
}

# ============================================================================
# EXPLICACIÓN DE OBJETIVOS (por qué esos macros)
# ============================================================================

EXPLICACION_OBJETIVOS = {
    'deficit': {
        'descripcion': 'DÉFICIT CALÓRICO (PERDER GRASA)',
        'calculo': 'Calorías: -15% vs mantenimiento',
        'proteina_razon': 'Proteína alta (1.8g/kg) preserva músculo durante pérdida de peso',
        'resultado_esperado': '-0.5kg/semana (grasa)',
        'duracion': '8-12 semanas máximo, luego descanso de 4-8 semanas',
        'notas': [
            'Come en déficit para reducir grasa corporal',
            'Mantén proteína alta para no perder músculo',
            'El cardio está OK, no es obligatorio',
            'Duerme bien (7-9 horas) para recuperación'
        ]
    },
    'mantenimiento': {
        'descripcion': 'MANTENIMIENTO (PRESERVAR PESO)',
        'calculo': 'Calorías: ~GET (ajustadas a tu actividad)',
        'proteina_razon': 'Proteína moderada-alta (1.8g/kg) para mantener masa muscular',
        'resultado_esperado': '±0kg/mes (peso estable)',
        'duracion': 'Indefinido, es tu baseline',
        'notas': [
            'Come matching your activity level',
            'Proteína suficiente para mantener músculos',
            'Ideal para "recomp" si es nuevo en gym'
        ]
    },
    'superavit': {
        'descripcion': 'SUPERÁVIT CALÓRICO (GANAR MASA)',
        'calculo': 'Calorías: +10% vs mantenimiento',
        'proteina_razon': 'Proteína alta (1.8g/kg) construcción de nuevo tejido muscular',
        'resultado_esperado': '+0.5kg/semana (incluye %agua y grasa)',
        'duracion': '8-12 semanas, luego déficit para "definir"',
        'notas': [
            'Come en superávit para ganar masa muscular',
            'Proteína es CRÍTICA para crecimiento',
            'Entreno de fuerza es OBLIGATORIO (pesas)',
            'Ganancia de grasa es normal (~20-30% de ganancia total)'
        ]
    }
}

# ============================================================================
# CONFIGURACIÓN DE RUTAS PARA PDF
# ============================================================================
# Logo desde BASE_DIR (dentro del ejecutable o carpeta del script)
RUTA_LOGO = os.path.join(BASE_DIR, "assets", "logo.png")

# Carpeta de documentos del usuario
DOCUMENTOS_DIR = os.path.join(os.path.expanduser("~"), "Documents")

# Carpeta principal para PDFs: Documentos/Metodo_Base_Planes
CARPETA_PRINCIPAL = os.path.join(DOCUMENTOS_DIR, "Metodo_Base_Planes")
os.makedirs(CARPETA_PRINCIPAL, exist_ok=True)

def limpiar_nombre(nombre: str) -> str:
    """Limpia el nombre del cliente para usarlo como nombre de carpeta válido en Windows."""
    return re.sub(r'[<>:"/\\|?*]', '', nombre).replace(" ", "_")

# ============================================================================
# GENERADOR DE PDF PROFESIONAL (con recomendaciones y legal)
# ============================================================================

class GeneradorPDFProfesional:
    def __init__(self, ruta_salida, ruta_logo=RUTA_LOGO):
        self.ruta_salida = ruta_salida
        self.ruta_logo = ruta_logo
        self.width, self.height = LETTER

    def _dibujar_logo(self, c):
        """Dibuja el logo en la parte superior derecha"""
        if os.path.exists(self.ruta_logo):
            try:
                logo = ImageReader(self.ruta_logo)

                ancho_logo = 120
                alto_logo = 70

                # Posición superior derecha con margen
                x = self.width - ancho_logo - 40
                y = self.height - 80

                c.drawImage(
                    logo,
                    x,
                    y,
                    width=ancho_logo,
                    height=alto_logo,
                    preserveAspectRatio=True,
                    mask='auto'
                )
            except Exception as e:
                print(f"Error al cargar logo: {e}")
        else:
            print(f"Logo no encontrado en: {self.ruta_logo}")

    def _dibujar_header(self, c, cliente):
        """Encabezado con datos del cliente (título a la izquierda, logo a la derecha)"""
        # TÍTULOS (alineados a la izquierda)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(50, self.height - 60, "PLAN NUTRICIONAL")
        
        c.setFillColor(colors.darkred)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, self.height - 78, "FITNESS GYM REAL DEL VALLE")

        # DATOS CLIENTE
        c.setFillColor(colors.lightgrey)
        c.rect(40, self.height - 150, 400, 60, fill=1, stroke=0)
        
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, self.height - 110, f"CLIENTE: {cliente.nombre.upper()}")
        
        c.setFont("Helvetica", 10)
        c.drawString(50, self.height - 125, f"Edad: {cliente.edad} | Peso: {cliente.peso_kg}kg | Altura: {cliente.estatura_cm}cm")
        c.drawString(50, self.height - 140, f"Objetivo: {cliente.objetivo.upper()} | Nivel: {cliente.nivel_actividad.capitalize()}")

        c.setStrokeColor(colors.black)
        c.setLineWidth(1)
        c.line(40, self.height - 160, self.width - 40, self.height - 160)

    def _dibujar_recomendaciones(self, c, y_inicial):
        """Dibuja la sección de recomendaciones básicas"""
        y = y_inicial
        
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, y, "RECOMENDACIONES BASICAS")
        y -= 20
        
        c.setFont("Helvetica", 10)
        tips = [
            "- Coccion: Utiliza aceite en aerosol (spray) para controlar la cantidad de grasa al cocinar.",
            "- Medidas: Las tazas y cucharas deben ser medidas estandar y rasas (no copeteadas).",
            "- Pesaje: Pesa los alimentos en crudo (antes de cocinar) salvo indicacion contraria.",
            "- Hidratacion: Manten una ingesta de agua constante de 2 a 3 litros diarios.",
            "- Ansiedad: Puedes consumir GELATINA SIN AZUCAR (light) libremente entre comidas.",
            "  (Ideal para controlar el apetito en etapas de deficit o mantenimiento)."
        ]
        
        for tip in tips:
            c.drawString(50, y, tip)
            y -= 15
            
        return y

    def _dibujar_disclaimer(self, c):
        """Disclaimer legal profesional y legible"""

        c.setFillColor(colors.black)  # Negro en lugar de gris
        c.setFont("Helvetica", 9)

        texto_legal = (
            "AVISO LEGAL: Este plan es una guia nutricional basada en algoritmos para poblacion general sana. "
            "No sustituye el diagnostico, consejo ni tratamiento de un medico o nutricionista clinico. "
            "El usuario asume la responsabilidad de su uso y debe suspenderlo si presenta malestar."
        )

        max_width = self.width - 100
        palabras = texto_legal.split(" ")
        lineas = []
        linea_actual = ""

        for palabra in palabras:
            prueba = linea_actual + palabra + " "
            if c.stringWidth(prueba, "Helvetica", 9) < max_width:
                linea_actual = prueba
            else:
                lineas.append(linea_actual.strip())
                linea_actual = palabra + " "

        if linea_actual:
            lineas.append(linea_actual.strip())

        y = 65  # Más arriba, mejor centrado visual

        for linea in lineas:
            c.drawCentredString(self.width / 2, y, linea)
            y -= 13

        c.setFont("Helvetica-Oblique", 8)
        c.drawRightString(self.width - 50, 40, "Pagina 1")

    def generar(self, cliente, plan):
        try:
            c = canvas.Canvas(self.ruta_salida, pagesize=LETTER)
            
            # Logo en la parte superior derecha
            self._dibujar_logo(c)
            
            # Header fijo
            self._dibujar_header(c, cliente)

            # --- CUERPO DEL PLAN ---
            y = self.height - 185
            
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 14)
            c.drawString(50, y, "Estructura Diaria - Semana 1")
            y -= 25

            comidas = ['desayuno', 'almuerzo', 'comida', 'cena']
            
            for nombre_comida in comidas:
                if nombre_comida in plan:
                    datos = plan[nombre_comida]
                    
                    # Fondo título comida
                    c.setFillColor(colors.whitesmoke)
                    c.rect(50, y-5, 510, 20, fill=1, stroke=0)
                    
                    # Texto título
                    c.setFillColor(colors.darkblue)
                    c.setFont("Helvetica-Bold", 11)
                    kcal = datos.get('kcal_real', 0)
                    c.drawString(55, y, f"{nombre_comida.upper()}  ({kcal:.0f} kcal)")
                    y -= 20
                    
                    # Alimentos
                    c.setFillColor(colors.black)
                    c.setFont("Helvetica", 11)
                    alimentos = datos.get('alimentos', {})
                    
                    if alimentos:
                        for alimento, gramos in alimentos.items():
                            nombre_ali = alimento.replace('_', ' ').capitalize()
                            c.drawString(70, y, f"- {nombre_ali}: {gramos:.0f}g")
                            y -= 15
                    else:
                        c.drawString(70, y, "Sin alimentos asignados")
                        y -= 15
                    
                    y -= 10 

            # --- AGREGAR RECOMENDACIONES ---
            if y < 150: 
                c.showPage()
                self._dibujar_logo(c)
                self._dibujar_header(c, cliente)
                y = self.height - 185
            
            y -= 10
            c.setStrokeColor(colors.lightgrey)
            c.line(50, y, self.width-50, y)
            y -= 20
            
            self._dibujar_recomendaciones(c, y)

            # --- DISCLAIMER LEGAL ---
            self._dibujar_disclaimer(c)

            c.save()
            return self.ruta_salida
            
        except Exception as e:
            print(f"Error generando PDF: {e}")
            return None

# ============================================================================
# MÍNIMOS REALISTAS POR ALIMENTO (porciones impracticables evitadas)
# ============================================================================

MINIMOS_POR_ALIMENTO = {
    # Cereales: mínimo 40g (porción práctica)
    'avena': 40,
    'pan_integral': 50,
    'pan_blanco': 50,
    'tortilla_maiz': 2,  # una tortilla = ~15g
    
    # Carbos densos: mínimo 50-100g (porción normal)
    'banana': 100,
    'arroz_blanco': 50,
    'arroz_integral': 50,
    'papa': 80,
    'camote': 80,
    
    # Proteínas: mínmínimo según tipo
    'salmon': 100,
    'pescado_blanco': 80,
    'pechuga_de_pollo': 80,
    'carne_magra_res': 90,
    
    # Grasas: mínimo si se usan
    'almendras': 20,
    'nueces': 20,
    'aguacate': 80,
}


# ============================================================================
# ALIMENTOS CON LÍMITES ESTRICTOS (sin expansión permitida, máximo 200g)
# ============================================================================
ALIMENTOS_LIMITE_ESTRICTO = {'frijoles'}  # Estos NO se pueden expandir 1.2x


# ============================================================================
# LÍMITES DUROS POR ALIMENTO (máx expansión 1.2x)
# ============================================================================

LIMITES_DUROS_ALIMENTOS = {
    'frijoles': 200,
    'arroz_blanco': 250,
    'arroz_integral': 250,
    'papa': 200,
    'camote': 200,
    'salmon': 200,
    'pechuga_de_pollo': 200,
    'carne_magra_res': 200,
    'pescado_blanco': 180,
    'pan_integral': 100,
    'avena': 80,
    'huevo': 200,
    'claras_huevo': 250,
    'yogurt': 150,
    'queso_panela': 50,
    'aguacate': 100,
    'aceite_de_oliva': 20,
    'mantequilla_mani': 40,
    'almendras': 40,
    'nueces': 40,
    'banana': 200,
    'platano': 200,
}

# ============================================================================
# CLASIFICACIÓN ESTRUCTURAL DE ALIMENTOS
# ============================================================================

PROTEINAS_ESTRUCTURALES = {
    'pechuga_de_pollo', 'carne_magra_res', 'pescado_blanco', 'salmon'
}

PROTEINAS_MIXTAS = {
    'huevo', 'yogurt', 'frijoles', 'lentejas', 'queso_panela'
}

CARBOS_DENSOS = {
    'arroz_blanco', 'arroz_integral', 'papa', 'camote'
}

CARBOS_SECUNDARIOS = {
    'pan_integral', 'tortilla_maiz', 'avena', 'banana'
}

LEGUMINOSAS = {
    'frijoles', 'lentejas', 'garbanzos'
}

# ============================================================================
# LÍMITES PORCENTUALES DE KCAL POR COMIDA
# ============================================================================

LIMITES_PORCENTUALES_KCAL = {
    'proteina_principal': 0.45,      # 45% máx
    'carb_principal': 0.50,          # 50% máx
    'grasas_puras': 0.30,            # 30% máx
    'leguminosas': 0.35,             # 35% máx (frijoles, lentejas, etc)
}


# ============================================================================
# SISTEMA DE ROTACIÓN DETERMINISTA (Sin estado persistente)
# ============================================================================

def generar_seed(cliente, semana: int = 1, gym_id: str = "default") -> int:
    """
    Genera un seed COMPLETAMENTE DETERMINISTA basado exclusivamente en:
    - gym_id: Identificador del gimnasio
    - cliente.id_cliente: ID único del cliente
    - cliente.peso_kg: Peso corporal
    - cliente.grasa_corporal_pct: Porcentaje de grasa
    - cliente.objetivo: Objetivo nutricional
    - semana: Número de semana/plan (para variación)
    
    GARANTIZADO: Mismo cliente + mismo gym + mismos datos = MISMO seed
    
    Args:
        cliente: Instancia de ClienteEvaluacion
        semana: Semana del plan (1, 2, 3, ...). default=1
        gym_id: Identificador del gimnasio. default="default"
        
    Returns:
        int: Seed numérico determinista usando SHA256
    """
    # Construir string determinista basado ÚNICAMENTE en los factores requeridos
    id_cliente = str(cliente.id_cliente).strip().upper()
    peso = float(cliente.peso_kg)
    grasa = float(cliente.grasa_corporal_pct)
    objetivo = str(cliente.objetivo).lower().strip()
    gym = str(gym_id).strip().lower()
    semana_int = int(semana)
    
    # Crear string determinista (orden importa)
    seed_string = f"{gym}:{id_cliente}:{peso}:{grasa}:{objetivo}:semana{semana_int}"
    
    # Hash SHA256 (reproducible entre ejecuciones, máquinas, idiomas, etc.)
    seed_hash = hashlib.sha256(seed_string.encode('utf-8')).hexdigest()
    
    # Convertir primeros 16 caracteres hex a int (representa 64 bits)
    seed_int = int(seed_hash[:16], 16)
    
    return seed_int


def generar_seed_bloques(cliente, gym_id: str = "default") -> tuple[int, int]:
    """
    Genera seeds para un bloque de 4 semanas (3 semanas base + 1 semana de ajuste).
    
    Semanas 1-3: Usan seed_base (estructura idéntica)
    Semana 4: Usa seed_variacion (ajuste leve)
    
    Args:
        cliente: Instancia de ClienteEvaluacion
        gym_id: Identificador del gimnasio
        
    Returns:
        tuple: (seed_base, seed_variacion)
        - seed_base: Para semanas 1-3 (estructura igual)
        - seed_variacion: Para semana 4 (ajuste leve)
    """
    # Normalizar valores (sin semana)
    id_cliente = str(cliente.id_cliente).strip().upper()
    peso = float(cliente.peso_kg)
    grasa = float(cliente.grasa_corporal_pct)
    objetivo = str(cliente.objetivo).lower().strip()
    gym = str(gym_id).strip().lower()
    
    # Seed base (para semanas 1-3): sin variación
    seed_base_string = f"{gym}:{id_cliente}:{peso}:{grasa}:{objetivo}:bloque_base"
    seed_base_hash = hashlib.sha256(seed_base_string.encode('utf-8')).hexdigest()
    seed_base = int(seed_base_hash[:16], 16)
    
    # Seed variación (para semana 4): con marcador de variación
    seed_var_string = f"{gym}:{id_cliente}:{peso}:{grasa}:{objetivo}:bloque_variacion"
    seed_var_hash = hashlib.sha256(seed_var_string.encode('utf-8')).hexdigest()
    seed_variacion = int(seed_var_hash[:16], 16)
    
    return seed_base, seed_variacion


def cargar_plan_anterior_cliente(cliente_id: str, directorio_planes: str = ".") -> dict | None:
    """
    Carga el último plan JSON del cliente para obtener peso_base_mes anterior.
    
    Args:
        cliente_id: ID único del cliente
        directorio_planes: Ruta donde buscar archivos plan_*.json
        
    Returns:
        dict: Último plan JSON encontrado o None si no existe
    """
    import json
    import os
    import glob
    
    try:
        # Buscar archivos plan_${cliente_id}_*.json ordenados por fecha
        pattern = f"plan_{cliente_id}_*.json"
        archivos = glob.glob(os.path.join(directorio_planes, pattern))
        
        if not archivos:
            return None
        
        # Cargar el más reciente (último creado)
        archivo_reciente = max(archivos, key=os.path.getctime)
        
        with open(archivo_reciente, 'r', encoding='utf-8') as f:
            plan_anterior = json.load(f)
        
        return plan_anterior
    except Exception as e:
        # Silenciosamente retornar None si hay error
        return None


class AjusteCaloricoMensual:
    """
    CAPA 2: Ajuste calórico mensual basado en progreso del cliente.
    
    INPUT: kcal_objetivo_base, peso_actual, objetivo, plan_anterior
    OUTPUT: tuple(kcal_objetivo_final, ajuste_aplicado: bool)
    
    RESPONSABILIDAD ÚNICA: Aplicar lógica de ajuste 5% una sola vez hasta cambio de peso.
    NO TOCA: Macros, estructura de comidas, generación de alimentos.
    NO DEPENDE: De capas 3-4.
    """
    
    MARGEN_TOLERANCIA_PESO = 0.3  # kg - diferencia mínima para considerar cambio
    FACTOR_AJUSTE_DEFICIT = 0.95  # Reducir 5% en déficit
    FACTOR_AJUSTE_SUPERAVIT = 1.05  # Aumentar 5% en superávit
    
    @staticmethod
    def aplicar_ajuste(
        cliente_id: str,
        peso_actual: float,
        objetivo: str,
        kcal_objetivo_base: float,
        plan_anterior: dict | None = None,
        directorio_planes: str = "."
    ) -> tuple[float, bool]:
        """
        Calcula ajuste calórico mensual basado en progreso del cliente.
        
        REGLAS DE NEGOCIO:
        - Peso NO cambió (<0.3kg) + déficit → reduce 5%
        - Peso NO cambió (<0.3kg) + superávit → aumenta 5%
        - Peso NO cambió (<0.3kg) + mantenimiento → mantiene
        - Peso cambió (≥0.3kg) → recalcula normal, resetea ajuste_aplicado
        
        El ajuste SOLO se aplica UNA VEZ hasta que haya cambio real de peso.
        
        Args:
            cliente_id: ID único del cliente
            peso_actual: Peso actual (kg)
            objetivo: 'deficit' | 'superavit' | 'mantenimiento'
            kcal_objetivo_base: Kcal base (sin ajuste) del motor
            plan_anterior: dict del plan anterior (auto-cargado si None)
            directorio_planes: Directorio para búsqueda de planes
        
        Returns:
            (kcal_objetivo_final, debe_aplicar_ajuste)
        
        Ejemplo:
            peso: 80.0kg → 80.2kg (diff <0.3) → ajuste! (-5%)
            peso: 80.0kg → 80.3kg (diff ≥0.3) → sin ajuste, reset
        """
        # Cargar plan anterior si no se proporciona
        if plan_anterior is None:
            plan_anterior = cargar_plan_anterior_cliente(cliente_id, directorio_planes)
        
        # Si no hay plan anterior, no hay ajuste posible
        if plan_anterior is None:
            return kcal_objetivo_base, False
        
        # Extraer metadatos del mes anterior
        meta_anterior = plan_anterior.get('metadata_mes_anterior', {})
        peso_base_mes_anterior = meta_anterior.get('peso_base_mes')
        ajuste_aplicado_anterior = meta_anterior.get('ajuste_aplicado', False)
        
        # Si no hay histórico, no hay ajuste
        if peso_base_mes_anterior is None:
            return kcal_objetivo_base, False
        
        # Comparar pesos con margen
        diferencia_peso = abs(peso_actual - peso_base_mes_anterior)
        peso_sin_cambio = diferencia_peso < AjusteCaloricoMensual.MARGEN_TOLERANCIA_PESO
        
        if peso_sin_cambio:
            # El peso no cambió → evaluar si aplicar ajuste
            if ajuste_aplicado_anterior:
                # Ajuste ya aplicado → no re-aplicar
                return kcal_objetivo_base, False
            else:
                # Ajuste NO aplicado aún → aplicar según objetivo
                if objetivo == "deficit":
                    kcal_ajustada = kcal_objetivo_base * AjusteCaloricoMensual.FACTOR_AJUSTE_DEFICIT
                    return kcal_ajustada, True
                elif objetivo == "superavit":
                    kcal_ajustada = kcal_objetivo_base * AjusteCaloricoMensual.FACTOR_AJUSTE_SUPERAVIT
                    return kcal_ajustada, True
                elif objetivo == "mantenimiento":
                    # Sin ajuste en mantenimiento
                    return kcal_objetivo_base, False
        else:
            # Peso cambió → recalcular normal, resetear ajuste
            return kcal_objetivo_base, False


def obtener_lista_rotada(lista: list, seed: int, meal_idx: int, plan_numero: int = 1) -> list:
    """
    Mezcla y rota una lista de forma determinista SIN eliminar alimentos.
    
    Cada plan_numero genera un ORDEN DIFERENTE de los mismos alimentos,
    lo que permite variedad entre planes sin perder opciones.
    
    Args:
        lista: Lista a mezclar (proteínas, carbos, grasas, etc.)
        seed: Seed generador del cliente
        meal_idx: Índice de comida (0=desayuno, 1=almuerzo, 2=comida, 3=cena)
        plan_numero: Número de plan (1, 2, 3, 4, ...) para variar el orden
        
    Returns:
        list: Lista reordenada (todos los alimentos, diferente orden por plan)
    """
    if not lista:
        return []
    
    # Crear generador aleatorio determinista con seed + plan_numero
    # Esto garantiza que cada plan_numero genere un orden diferente
    combined_seed = seed + (plan_numero * 7919)  # 7919 es primo para mejor distribución
    rng = random.Random(combined_seed)
    
    lista_mezclada = lista.copy()
    rng.shuffle(lista_mezclada)
    
    # Rotar según comida - cada comida empieza en punto diferente
    rotated = lista_mezclada[meal_idx:] + lista_mezclada[:meal_idx]
    
    # Rotación adicional basada en plan_numero para variedad entre planes
    # Esto hace que el primer alimento de cada comida sea diferente en cada plan
    if plan_numero > 1 and len(rotated) > 1:
        offset = (plan_numero - 1) % len(rotated)
        rotated = rotated[offset:] + rotated[:offset]
    
    return rotated


def aplicar_penalizacion_semana(lista: list, seed: int, semana: int, 
                                factor_penalizacion: float = 0.8) -> list:
    """
    Penaliza alimentos en semanas posteriores para variar el plan.
    
    Lógica:
    - Semana 1: Sin penalización (lista base)
    - Semana 2-4: Remover X% de alimentos del inicio (con factor_penalizacion)
    
    Args:
        lista: Lista original de alimentos
        seed: Seed del cliente (para reproducibilidad)
        semana: Semana (1-4)
        factor_penalizacion: Qué porcentaje de alimentos remover (default 0.8 = 20% removal)
        
    Returns:
        list: Lista penalizada (alimentos movidos al final, no eliminados)
    """
    if semana <= 1 or len(lista) <= 2:
        # Semana 1 o lista muy pequeña: sin penalización
        return lista
    
    # Determinar cuántos alimentos penalizar (máx 30% en semana 4)
    # Semana 2: penaliza ~10%, Semana 3: ~20%, Semana 4: ~30%
    porcentaje_penalizacion = 0.10 * (semana - 1)  # 0%, 10%, 20%, 30%
    cantidad_penalizar = max(1, int(len(lista) * porcentaje_penalizacion))
    
    # Usar seed para decidir CUÁLES alimentos penalizar (determinista)
    rng = random.Random(seed + semana)  # Seed varìa con semana para diferente selección
    alimentos_penalizar = rng.sample(lista, min(cantidad_penalizar, len(lista)))
    
    # Mover penalizados al final (no eliminar)
    lista_penalizada = [a for a in lista if a not in alimentos_penalizar] + alimentos_penalizar
    
    return lista_penalizada


# ============================================================================
# #2 MODELO DE DATOS: Cliente y Evaluación
# ============================================================================

@dataclass
class ClienteEvaluacion:
    """Modelo de datos para la evaluación de un cliente de gym."""
    
    # Datos básicos del cliente (REQUERIDOS)
    nombre: str | None = None
    telefono: str | None = None
    edad: int | None = None
    peso_kg: float | None = None
    estatura_cm: float | None = None
    grasa_corporal_pct: float | None = None
    nivel_actividad: str | None = None
    objetivo: str | None = None
    
    # ID único OPCIONAL (con defaults) - va después
    id_cliente: str = field(default_factory=lambda: str(uuid.uuid4())[:8].upper())
    
    # Preferencias y cálculos OPCIONALES
    factor_actividad: float = 1.2
    
    # Metadata OPCIONAL
    fecha_creacion: str = field(default_factory=lambda: datetime.now().isoformat())
    validado: bool = False
    errores: list = field(default_factory=list)
    
    # Cálculos del motor (Katch-McArdle) OPCIONALES
    masa_magra: float | None = None
    tmb: float | None = None
    get_total: float | None = None
    kcal_objetivo: float | None = None
    proteina_g: float | None = None
    grasa_g: float | None = None
    carbs_g: float | None = None
    kcal_proteina: float | None = None
    kcal_grasa: float | None = None
    kcal_carbs: float | None = None
    
    def __repr__(self) -> str:
        return (f"ClienteEvaluacion(id={self.id_cliente}, nombre={self.nombre}, "
                f"edad={self.edad}, peso={self.peso_kg}kg, estatura={self.estatura_cm}cm, "
                f"grasa={self.grasa_corporal_pct}%, actividad={self.nivel_actividad}, "
                f"objetivo={self.objetivo}, validado={self.validado})")


# ============================================================================
# #5-#11 MOTOR: Katch-McArdle, GET, Objetivo y Macronutrientes
# ============================================================================

class MotorNutricional:
    """Calcula masa magra, TMB, GET, objetivo de calorías y macronutrientes."""
    
    @staticmethod
    def calcular_masa_magra(peso_kg: float, grasa_pct: float) -> float:
        """
        Calcula masa magra (Lean Body Mass).
        
        Fórmula (#5):
            masa_magra = peso * (1 - %grasa / 100)
        """
        masa_magra = peso_kg * (1 - grasa_pct / 100)
        return masa_magra
    
    @staticmethod
    def calcular_tmb(masa_magra: float) -> float:
        """
        Calcula Tasa Metabólica Basal usando Katch-McArdle.
        
        Fórmula (#6):
            TMB = 370 + (21.6 * masa_magra)
        
        NOTA: Solo Katch-McArdle. No Mifflin-St Jeor. No Harris-Benedict.
        """
        tmb = 370 + (21.6 * masa_magra)
        return tmb
    
    @staticmethod
    def calcular_get(tmb: float, factor_actividad: float) -> float:
        """
        Calcula Gasto Energético Total.
        
        Fórmula (#7):
            GET = TMB * factor_actividad
        
        Factor de actividad:
            nula = 1.2, leve = 1.375, moderada = 1.55, intensa = 1.725
        """
        get_total = tmb * factor_actividad
        return get_total
    
    @staticmethod
    def calcular_kcal_objetivo(get_total: float, objetivo: str) -> float:
        """
        Ajusta GET según objetivo.
        
        Fórmula (#8):
            déficit:      kcal_objetivo = GET * 0.85
            mantenimiento: kcal_objetivo = GET
            superávit:     kcal_objetivo = GET * 1.10
        """
        objetivo = objetivo.lower().strip()
        if objetivo == 'deficit':
            kcal_objetivo = get_total * 0.85
        elif objetivo == 'superavit':
            kcal_objetivo = get_total * 1.10
        else:  # mantenimiento
            kcal_objetivo = get_total
        return kcal_objetivo
    
    @staticmethod
    def calcular_macros(peso_kg: float, kcal_objetivo: float) -> dict:
        """
        Calcula proteína, grasas y carbohidratos cierre por energía.
        
        Fórmula (#9): Proteína = 1.8 g * peso => kcal_proteína = proteína * 4
        Fórmula (#10): Grasas = 0.8 g * peso => kcal_grasa = grasas * 9
        Fórmula (#11): Carbohidratos = kcal_restantes / 4
        
        Si carbohidratos < 0:
            Ajustar grasa a 0.6 g/kg y recalcular.
        
        Retorna dict con proteína_g, grasa_g, carbs_g y sus kcal correspondientes.
        """
        # Proteína: 1.8 g/kg
        proteina_g = 1.8 * peso_kg
        kcal_proteina = proteina_g * 4
        
        # Grasa: 0.8 g/kg
        grasa_g = 0.8 * peso_kg
        kcal_grasa = grasa_g * 9
        
        # Carbohidratos: cierre por energía
        kcal_restantes = kcal_objetivo - (kcal_proteina + kcal_grasa)
        carbs_g = kcal_restantes / 4
        kcal_carbs = carbs_g * 4
        
        # Ajuste si carbs < 0: reducir grasa a 0.6 g/kg
        if carbs_g < 0:
            grasa_g = 0.6 * peso_kg
            kcal_grasa = grasa_g * 9
            kcal_restantes = kcal_objetivo - (kcal_proteina + kcal_grasa)
            carbs_g = kcal_restantes / 4
            kcal_carbs = carbs_g * 4
        
        return {
            'proteina_g': proteina_g,
            'grasa_g': grasa_g,
            'carbs_g': carbs_g,
            'kcal_proteina': kcal_proteina,
            'kcal_grasa': kcal_grasa,
            'kcal_carbs': kcal_carbs,
        }
    
    @classmethod
    def calcular_motor(cls, cliente: 'ClienteEvaluacion') -> 'ClienteEvaluacion':
        """
        Ejecuta todo el flujo del motor: masa magra => TMB => GET => kcal_objetivo => macros.
        """
        # #5 Masa magra
        cliente.masa_magra = cls.calcular_masa_magra(
            cliente.peso_kg, 
            cliente.grasa_corporal_pct
        )
        
        # #6 TMB
        cliente.tmb = cls.calcular_tmb(cliente.masa_magra)
        
        # #7 GET
        cliente.get_total = cls.calcular_get(cliente.tmb, cliente.factor_actividad)
        
        # #8 Kcal objetivo
        cliente.kcal_objetivo = cls.calcular_kcal_objetivo(
            cliente.get_total, 
            cliente.objetivo
        )
        
        # #9-#11 Macronutrientes
        macros = cls.calcular_macros(cliente.peso_kg, cliente.kcal_objetivo)
        cliente.proteina_g = macros['proteina_g']
        cliente.grasa_g = macros['grasa_g']
        cliente.carbs_g = macros['carbs_g']
        cliente.kcal_proteina = macros['kcal_proteina']
        cliente.kcal_grasa = macros['kcal_grasa']
        cliente.kcal_carbs = macros['kcal_carbs']
        
        return cliente


# ============================================================================
# #12-#17 PLAN BUILDER: Distribución, selección, gramos, cierre y salida
# ============================================================================

# ============================================================================
# #12 DISTRIBUIDOR DE COMIDAS
# ============================================================================

class ConstructorMealStructure:
    """
    Constructor de estructura de comida garantizando contrato de capa 3.
    
    RESPONSABILIDAD ÚNICA: Construir dict de comida con estructura contractual.
    CONTRATO GARANTIZADO: Siempre retorna dict con todas las keys obligatorias:
      - kcal_objetivo: float (NUNCA falta)
      - macros_objetivo: dict
      - alimentos: dict
      - kcal_real: float
      - desviacion_pct: float
    """
    
    @staticmethod
    def construir(
        nombre_comida: str,
        kcal_objetivo: float,
        macros_objetivo: dict,
        alimentos_dict: dict,
        macros_comida: dict = None,
    ) -> dict:
        """
        Construye estructura de comida completa con validación contractual.
        
        Args:
            nombre_comida: 'desayuno', 'almuerzo', 'comida', 'cena'
            kcal_objetivo: float - kcal objetivo para esta comida (POST-AJUSTE)
            macros_objetivo: dict - macros distribuidos
            alimentos_dict: dict - {alimento: gramos, ...}
            macros_comida: dict - referencia de macros (para debugging)
            
        Returns:
            dict: Estructura completa que cumple contrato
            
        Excepciones:
            AssertionError: Si kcal_objetivo no es válido
        """
        # Validaciones de precondición
        assert isinstance(kcal_objetivo, (int, float)), f"kcal_objetivo debe ser número, es {type(kcal_objetivo)}"
        assert kcal_objetivo > 0, f"kcal_objetivo debe ser > 0, es {kcal_objetivo}"
        assert isinstance(alimentos_dict, dict), f"alimentos_dict debe ser dict"
        
        # Redondear gramos a múltiplos de 10 antes de calcular kcal_real
        alimentos_dict = {
            ali: round(gramos / 10) * 10
            for ali, gramos in alimentos_dict.items()
        }
        
        # ====================================================================
        # VALIDACIÓN ESTRUCTURAL FINAL: Limitar fuentes de carbohidrato
        # ====================================================================
        # Determinar meal_idx desde nombre_comida
        meal_idx_map = {'desayuno': 0, 'almuerzo': 1, 'comida': 2, 'cena': 3}
        meal_idx = meal_idx_map.get(nombre_comida, 0)
        
        # Determinar max_carbs según meal_idx
        if meal_idx in (1, 2):  # almuerzo o comida
            max_carbs = 2
        else:  # desayuno (0) o cena (3)
            max_carbs = 1
        
        # Construir set de alimentos que cuentan como fuente de carb
        carbs_set = set(CATEGORIAS.get('carbs', []))
        carbs_set.update(LEGUMINOSAS)  # frijoles, lentejas, garbanzos
        
        # Identificar fuentes de carb actuales en alimentos_dict
        fuentes_carb = [(ali, gramos) for ali, gramos in alimentos_dict.items() if ali in carbs_set]
        
        # Si excede max_carbs, limitar
        if len(fuentes_carb) > max_carbs:
            # Ordenar por gramos descendente y mantener solo las primeras max_carbs
            fuentes_carb_ordenadas = sorted(fuentes_carb, key=lambda x: x[1], reverse=True)
            fuentes_a_mantener = set(ali for ali, _ in fuentes_carb_ordenadas[:max_carbs])
            fuentes_a_eliminar = [ali for ali, _ in fuentes_carb if ali not in fuentes_a_mantener]
            
            # Eliminar fuentes excedentes
            for ali in fuentes_a_eliminar:
                del alimentos_dict[ali]
        
        # ====================================================================
        # FIN VALIDACIÓN ESTRUCTURAL
        # ====================================================================
        
        # Calcular kcal reales
        kcal_real = 0.0
        for ali_nombre, gramos in alimentos_dict.items():
            if ali_nombre in ALIMENTOS_BASE:
                kcal_real += gramos * (ALIMENTOS_BASE[ali_nombre]['kcal'] / 100)
        
        # Calcular desviación
        desviacion_pct = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        # Construir estructura contractual (NUNCA omitir kcal_objetivo)
        comida_estructurada = {
            'kcal_objetivo': kcal_objetivo,  # ← OBLIGATORIO, NUNCA omitir
            'macros_objetivo': macros_objetivo,
            'alimentos': alimentos_dict if alimentos_dict else {},  # dict vacío mínimo
            'kcal_real': kcal_real,
            'desviacion_pct': desviacion_pct,
        }
        
        # Validar contrato antes de retornar
        es_valida, errores = MealStructureContract.validar(comida_estructurada, nombre_comida)
        if not es_valida:
            # Log de errores pero NO fallar (es comida incompleta)
            print(f"⚠️ ALERTA: {nombre_comida} no cumple contrato:")
            for error in errores:
                print(f"   {error}")
        
        return comida_estructurada


class DistribuidorComidas:
    """
    CAPA 3a: Distribuye macros por comida (20/25/30/25).
    
    RESPONSABILIDAD: Distribuir kcal_objetivo_final y macros según porcentajes fijos.
    NO TOCA: Selección de alimentos, cálculo de energía, estructura de comida.
    """
    
    @staticmethod
    def distribuir(kcal_objetivo: float, proteina_g: float, grasa_g: float, carbs_g: float) -> dict:
        """
        Distribuye caloría y macros según: Desayuno 20%, Almuerzo 25%, Comida 30%, Cena 25%.
        """
        distribucion = {
            'desayuno': {
                'kcal': kcal_objetivo * 0.20,
                'proteina': proteina_g * 0.20,
                'grasa': grasa_g * 0.20,
                'carbs': carbs_g * 0.20,
            },
            'almuerzo': {
                'kcal': kcal_objetivo * 0.25,
                'proteina': proteina_g * 0.25,
                'grasa': grasa_g * 0.25,
                'carbs': carbs_g * 0.25,
            },
            'comida': {
                'kcal': kcal_objetivo * 0.30,
                'proteina': proteina_g * 0.30,
                'grasa': grasa_g * 0.30,
                'carbs': carbs_g * 0.30,
            },
            'cena': {
                'kcal': kcal_objetivo * 0.25,
                'proteina': proteina_g * 0.25,
                'grasa': grasa_g * 0.25,
                'carbs': carbs_g * 0.25,
            },
        }
        return distribucion


class SelectorAlimentos:
    """#13: Selecciona proteína/carb/grasa con rotación por comida."""
    
    @staticmethod
    def seleccionar_lista(tipo: str, meal_idx: int = 0, alimentos_usados=None, seed: int = None, plan_numero: int = 1) -> list:
        """
        Retorna lista de alimentos para iteración (rotado de forma DETERMINISTA).
        
        Args:
            tipo: 'proteina', 'carbs', 'grasa', 'fruta'
            meal_idx: Índice de comida (0=desayuno, 1=almuerzo, 2=comida, 3=cena)
            alimentos_usados: set() de alimentos ya usados en comidas anteriores (intra-plan)
            seed: Seed determinista para rotación (si None, usa rotación simple por meal_idx)
            
        Returns:
            list: Lista de alimentos rotada y parcialmente penalizada (nunca elimina completamente)
        """
        if alimentos_usados is None:
            alimentos_usados = set()
        
        # Base listas sin contexto
        proteinas = ['pechuga_de_pollo', 'carne_magra_res', 'pescado_blanco', 'salmon', 'queso_panela', 'huevo',
                     'claras_huevo', 'yogurt_griego_light', 'proteina_suero']
        carbs = ['arroz_blanco', 'arroz_integral', 'papa', 'camote', 'pan_integral', 'avena',
                 'tortilla_maiz', 'frijoles']
        frutas = ['manzana', 'platano', 'papaya', 'naranja', 'mango', 'melon', 'piña']
        grasas = ['aguacate', 'nueces']  # ✅ ALMENDRAS SOLO EN DESAYUNO, MANTEQUILLA_MANI SOLO EN ALMUERZO
        
        # Ajustes por comida (contexto - SIEMPRE se aplica)
        if meal_idx == 0:  # desayuno
            # PROTEÍNAS PERMITIDAS SOLO EN DESAYUNO (sin carnes ni pescado)
            proteinas_permitidas_desayuno = [
                'huevo',
                'claras_huevo',
                'yogurt_griego_light',
                'proteina_suero',
                'queso_panela'
            ]
            proteinas = [p for p in proteinas if p in proteinas_permitidas_desayuno]
            if not proteinas:
                proteinas = ['huevo']  # fallback
            # carbs: opciones ligeras para desayuno (más variedad)
            carbs = ['avena', 'pan_integral', 'tortilla_maiz', 'banana']
            # grasas: ✅ ALMENDRAS SOLO PARA DESAYUNO
            grasas = ['almendras', 'nueces']
            # frutas: disponibles en desayuno
        elif meal_idx == 1:  # almuerzo (ligero/balanceado)
            # proteínas: excluir huevo (solo en desayuno)
            proteinas = [p for p in proteinas if p not in ('huevo', 'claras_huevo')]
            # proteínas: excluir yogur griego (tiene carbs, desajusta el almuerzo)
            proteinas = [p for p in proteinas if p != 'yogurt_griego_light']
            # almuerzo: PRIORIZAR PROTEÍNAS LIGERAS
            ligeras = ['queso_panela', 'pescado_blanco', 'pechuga_de_pollo']
            otras = [p for p in proteinas if p not in ligeras]
            proteinas = ligeras + otras
            # carbs: excluir solo arroz, énfasis en tortilla
            carbs = [c for c in carbs if c != 'arroz_blanco']
            if 'tortilla_maiz' in carbs:
                carbs = ['tortilla_maiz'] + [c for c in carbs if c != 'tortilla_maiz']
            # grasas: ✅ MANTEQUILLA_MANI SOLO PARA ALMUERZO
            grasas = ['aguacate', 'nueces', 'mantequilla_mani']
        elif meal_idx == 2:  # comida (principal, más flexible)
            # proteínas: excluir huevo (solo en desayuno)
            proteinas = [p for p in proteinas if p not in ('huevo', 'claras_huevo')]
            # proteínas: excluir yogur griego (tiene carbs, desajusta la comida)
            proteinas = [p for p in proteinas if p != 'yogurt_griego_light']
            # proteínas: PENALIZAR BAJA DENSIDAD - queso_panela solo en desayuno/almuerzo
            proteinas = [p for p in proteinas if p != 'queso_panela']
            # PRIORIZAR PROTEÍNAS DE ALTA DENSIDAD CALÓRICA
            alta_densidad = ['pechuga_de_pollo', 'salmon', 'carne_magra_res', 'pescado_blanco']
            otras = [p for p in proteinas if p not in alta_densidad]
            proteinas = alta_densidad + otras
            # frutas: NO en comida (sin carbos extra)
            frutas = []
        elif meal_idx == 3:  # cena
            # proteínas: excluir huevo (solo en desayuno)
            proteinas = [p for p in proteinas if p not in ('huevo', 'claras_huevo')]
            # proteínas: preferir magras y evitar grasas y lácteos pesados
            proteinas = [p for p in proteinas if p not in ('salmon', 'carne_magra_res', 'queso_panela', 'yogurt_griego_light')]
            # penalizar suero en cena
            proteinas = [p for p in proteinas if p != 'proteina_suero']
            # carbs: densos deben ir al final de la lista
            dense = ['arroz_blanco', 'arroz_integral', 'papa', 'camote']
            other = [c for c in carbs if c not in dense]
            carbs = other + dense
            # penalizar tortilla en cena
            carbs = [c for c in carbs if c != 'tortilla_maiz']
            # grasas: evitar aguacate en cena
            grasas = [g for g in grasas if g != 'aguacate']
            # frutas: disponibles en cena
        
        # ✅ APLICAR ROTACIÓN DETERMINISTA (si seed proporcionado)
        # Si no hay seed, usar rotación simple por meal_idx
        if seed is not None and seed != 0:
            proteinas = obtener_lista_rotada(proteinas, seed, meal_idx, plan_numero)
            carbs = obtener_lista_rotada(carbs, seed, meal_idx, plan_numero)
            frutas = obtener_lista_rotada(frutas, seed, meal_idx, plan_numero)
            grasas = obtener_lista_rotada(grasas, seed, meal_idx, plan_numero)
        else:
            # Fallback: rotación simple (para compatibilidad con código antiguo)
            if proteinas:
                proteinas = proteinas[meal_idx:] + proteinas[:meal_idx]
            if carbs:
                carbs = carbs[meal_idx:] + carbs[:meal_idx]
            if frutas:
                frutas = frutas[meal_idx:] + frutas[:meal_idx]
            if grasas:
                grasas = grasas[meal_idx:] + grasas[:meal_idx]
        
        # ✅ PENALIZACIÓN INTRA-PLAN: Deprioritizar alimentos ya usados (NO eliminar)
        # Si quedan alimentos nuevos (≥1), priorizar los nuevos
        # Si NO quedan alimentos nuevos, usar los penalizados (moverlos al final)
        
        proteinas_nuevas = [p for p in proteinas if p not in alimentos_usados]
        if proteinas_nuevas and len(proteinas_nuevas) >= 1:
            # Hay opciones nuevas: usar algunos nuevos pero mantener acceso a todos
            # Estrategia: nuevos primero, luego penalizados
            proteinas_penalizadas = [p for p in proteinas if p in alimentos_usados]
            proteinas = proteinas_nuevas + proteinas_penalizadas
        # Si no hay nuevas, usar todas (proteinas sigue igual)
        
        carbs_nuevos = [c for c in carbs if c not in alimentos_usados]
        if carbs_nuevos and len(carbs_nuevos) >= 1:
            carbs_penalizados = [c for c in carbs if c in alimentos_usados]
            carbs = carbs_nuevos + carbs_penalizados
        
        frutas_nuevas = [f for f in frutas if f not in alimentos_usados]
        if frutas_nuevas and len(frutas_nuevas) >= 1:
            frutas_penalizadas = [f for f in frutas if f in alimentos_usados]
            frutas = frutas_nuevas + frutas_penalizadas
        
        grasas_nuevas = [g for g in grasas if g not in alimentos_usados]
        if grasas_nuevas and len(grasas_nuevas) >= 1:
            grasas_penalizadas = [g for g in grasas if g in alimentos_usados]
            grasas = grasas_nuevas + grasas_penalizadas
        
        # Mapeo final
        seleccion_map = {
            'proteina': proteinas,
            'carbs': carbs,
            'grasa': grasas,
            'fruta': frutas,
        }
        
        lista = seleccion_map.get(tipo, proteinas)
        return lista if lista else ['pechuga_de_pollo'] if tipo == 'proteina' else []
    
    @staticmethod
    def seleccionar(tipo: str) -> str:
        """
        Selecciona primer alimento del tipo (deprecated, use seleccionar_lista).
        """
        proteinas = ['pechuga_de_pollo', 'carne_magra_res', 'pescado_blanco', 'salmon', 'queso_panela', 'huevo']
        carbs = ['arroz_blanco', 'papa', 'camote', 'pan_integral', 'avena', 'tortilla_maiz', 'frijoles']
        grasas = ['aceite_de_oliva', 'nueces', 'aguacate', 'almendras', 'mantequilla_mani']
        
        seleccion_map = {
            'proteina': proteinas,
            'carbs': carbs,
            'grasa': grasas,
        }
        
        opciones = seleccion_map.get(tipo, proteinas)
        return opciones[0]


# ============================================================================
# #14B NUEVO FLUJO: Cálculo por fases (Proteína → Carbs → Grasas)
# ============================================================================

class CalculadorGramosNuevo:
    """
    Nueva arquitectura: Asignación secuencial por macronutriente.
    Fases: Proteína (CONGELADA) → Carbs → Grasas → Validación energética
    """
    
    @staticmethod
    def asignar_proteina_estructural(
        macro_proteina_g: float,
        lista_proteinas: list,
        meal_idx: int,
        penalizados: set = None,
        alimentos_usados_plan: set = None
    ) -> tuple[dict, float, bool]:
        """
        FASE 1: Asigna proteína estructural (la más importante, CONGELADA).
        
        REGLAS CRÍTICAS:
        1. Toda comida debe tener 1 proteína estructural O 2 mixtas
        2. Leguminosas NUNCA como única proteína en cena (meal_idx=3)
        3. Si alimento ya se usó hoy, su límite baja 20%
        4. Validación: estructura de proteína correcta
        
        Escala de fallback:
        1. Una fuente estructural ≥ 80g → Éxito
        2. Una fuente 60-80g + validación → Aceptable
        3. Dos mixtas (60+40) → Aceptable
        4. Fallback a pechuga (siempre disponible)
        
        Returns:
            tuple: (dict resultado, float kcal_proteina, bool fue_congelada)
        """
        penalizados = penalizados or set()
        alimentos_usados_plan = alimentos_usados_plan or set()
        resultado = {}
        kcal_total = 0.0
        
        # ============================================================
        # FUNCIÓN AUXILIAR: Aplica penalización de 20% si se repite
        # ============================================================
        def aplicar_penalizacion_repeticion(limite_original: float, alimento: str) -> float:
            """Si el alimento ya se usó en el día, reduce límite 20%"""
            if alimento in alimentos_usados_plan:
                return limite_original * 0.80  # 20% penalización
            return limite_original
        
        # Reorganizar lista: normales → usadas → penalizadas
        lista_ordenada = []
        lista_penalizada = []
        lista_usada = []
        
        for alimento in lista_proteinas:
            if alimento in penalizados:
                lista_penalizada.append(alimento)
            elif alimento in alimentos_usados_plan:
                lista_usada.append(alimento)
            else:
                lista_ordenada.append(alimento)
        
        lista_final = lista_ordenada + lista_usada + lista_penalizada
        if not lista_final:
            lista_final = lista_proteinas
        
        # ============================================================
        # INTENTO 1: Una proteína estructural ≥ 80g
        # ============================================================
        for alimento_nombre in lista_final:
            if alimento_nombre not in PROTEINAS_ESTRUCTURALES:
                continue  # Solo buscar estructurales aquí
            
            alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
            densidad_proteina = alimento.get('proteina', 1)
            
            if densidad_proteina <= 0:
                continue
            
            gramos_posibles = macro_proteina_g / (densidad_proteina / 100)
            limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
            limite = aplicar_penalizacion_repeticion(limite, alimento_nombre)
            gramos_final = min(gramos_posibles, limite)
            
            minimo = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
            if gramos_final < minimo:
                continue
            
            if gramos_final >= 80:
                # ✅ ÉXITO: Una proteína estructural pura
                resultado[alimento_nombre] = gramos_final
                kcal_total = gramos_final * (alimento.get('kcal', 0) / 100)
                return resultado, kcal_total, True
        
        # ============================================================
        # INTENTO 2: Dos proteínas mixtas (solo en almuerzo)
        # ============================================================
        if meal_idx == 1:  # Almuerzo solo
            proteina_acum = 0.0
            kcal_acum = 0.0
            mixtas_asignadas = {}
            
            for alimento_nombre in lista_final[:5]:  # Máximo 5 para buscar 2
                if alimento_nombre not in PROTEINAS_MIXTAS:
                    continue
                
                # Validar: leguminosas no hay solas en cena (pero en almuerzo sí)
                alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
                densidad = alimento.get('proteina', 1)
                
                if densidad <= 0:
                    continue
                
                gramos_posibles = (macro_proteina_g - proteina_acum) / (densidad / 100)
                limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
                limite = aplicar_penalizacion_repeticion(limite, alimento_nombre)
                gramos_final = min(gramos_posibles, limite)
                
                minimo = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
                if gramos_final < minimo:
                    continue
                
                proteina_aportada = gramos_final * (densidad / 100)
                kcal_ali = gramos_final * (alimento.get('kcal', 0) / 100)
                
                if proteina_aportada >= 40:  # Mínimo 40g por fuente
                    mixtas_asignadas[alimento_nombre] = gramos_final
                    proteina_acum += proteina_aportada
                    kcal_acum += kcal_ali
                
                if len(mixtas_asignadas) >= 2 and proteina_acum >= 90:
                    # ✅ ÉXITO: Dos mixtas sumando ≥90g
                    return mixtas_asignadas, kcal_acum, True
        
        # ============================================================
        # INTENTO 3: Una mixta en comida principal (si no hay estructural)
        # ============================================================
        if meal_idx != 3:  # NO en cena
            for alimento_nombre in lista_final:
                if alimento_nombre not in PROTEINAS_MIXTAS:
                    continue
                
                # Leguminosas máximo 35% kcal en comida
                if alimento_nombre in LEGUMINOSAS:
                    # Este validador se hace al final con kcal reales
                    pass
                
                alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
                densidad = alimento.get('proteina', 1)
                
                if densidad <= 0:
                    continue
                
                gramos_posibles = macro_proteina_g / (densidad / 100)
                limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
                limite = aplicar_penalizacion_repeticion(limite, alimento_nombre)
                gramos_final = min(gramos_posibles, limite)
                
                minimo = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
                if gramos_final < minimo:
                    continue
                
                if gramos_final >= 60:
                    resultado[alimento_nombre] = gramos_final
                    kcal_total = gramos_final * (alimento.get('kcal', 0) / 100)
                    return resultado, kcal_total, True
        
        # ============================================================
        # FALLBACK: Pechuga de pollo (siempre disponible, es estructural)
        # ============================================================
        pechuga_name = 'pechuga_de_pollo'
        pechuga = ALIMENTOS_BASE.get(pechuga_name, {})
        if pechuga and pechuga.get('proteina', 0) > 0:
            densidad = pechuga['proteina']
            gramos_posibles = macro_proteina_g / (densidad / 100)
            limite = LIMITES_DUROS_ALIMENTOS.get(pechuga_name, 999)
            limite = aplicar_penalizacion_repeticion(limite, pechuga_name)
            gramos_final = min(gramos_posibles, limite)
            kcal = gramos_final * (pechuga.get('kcal', 0) / 100)
            return {pechuga_name: gramos_final}, kcal, True
        
        # Last resort fallback
        if lista_final:
            alimento_nombre = lista_final[0]
            alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
            densidad = alimento.get('proteina', 1)
            if densidad > 0:
                gramos = macro_proteina_g / (densidad / 100)
                limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
                limite = aplicar_penalizacion_repeticion(limite, alimento_nombre)
                gramos_final = min(gramos, limite)
                kcal = gramos_final * (alimento.get('kcal', 0) / 100)
                return {alimento_nombre: gramos_final}, kcal, True
        
        return {}, 0.0, False
    
    @staticmethod
    def asignar_carbs(
        macro_carbs_g: float,
        carbs_aportados_por_proteina: float,
        lista_carbs: list,
        meal_idx: int,
        alimentos_usados_plan: set = None
    ) -> tuple[dict, float]:
        """
        FASE 2: Asigna carbohidratos (flexibles).
        
        - Límite de fuentes según meal_idx:
          - Almuerzo (1) → 2 fuentes
          - Comida (2) → 2 fuentes
          - Desayuno (0) → 1 fuente
          - Cena (3) → 1 fuente
        - Leguminosas (frijoles, lentejas, garbanzos) cuentan como fuente de carb
        - Respeta mínimos prácticos
        - No toca proteína
        
        Returns:
            tuple: (dict resultado, float kcal_carbs)
        """
        alimentos_usados_plan = alimentos_usados_plan or set()
        resultado = {}
        kcal_total = 0.0
        
        carbs_restantes = macro_carbs_g - carbs_aportados_por_proteina
        if carbs_restantes <= 0:
            return resultado, kcal_total
        
        # Reordenar: no usadas primero
        lista_ordenada = [a for a in lista_carbs if a not in alimentos_usados_plan]
        lista_usadas = [a for a in lista_carbs if a in alimentos_usados_plan]
        lista_final = lista_ordenada + lista_usadas
        
        # Definir máximo de fuentes de carb según comida
        # Almuerzo (1) y Comida (2) permiten 2 fuentes; Desayuno (0) y Cena (3) solo 1
        if meal_idx in (1, 2):  # almuerzo o comida
            max_carbs = 2
        else:  # desayuno (0) o cena (3)
            max_carbs = 1
        
        # Definir qué alimentos cuentan como fuente de carb
        # Incluye: carbs de CATEGORIAS + LEGUMINOSAS
        carbs_set = set(CATEGORIAS.get('carbs', []))
        carbs_set.update(LEGUMINOSAS)  # frijoles, lentejas, garbanzos
        
        # PASO CLAVE: Construir lista de candidatos de carb y limitarla ANTES de iterar
        candidatos = [ali for ali in lista_final if ali in carbs_set]
        candidatos = candidatos[:max_carbs]  # Limitar explícitamente
        
        # Iterar ÚNICAMENTE sobre la lista limitada de candidatos
        for alimento_nombre in candidatos:
            if carbs_restantes <= 0:
                break
            
            alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
            densidad = alimento.get('carbs', 1)
            
            if densidad <= 0:
                continue
            
            gramos_posibles = carbs_restantes / (densidad / 100)
            limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
            # Frijoles: límite ESTRICTO sin expansión (200g máximo, sin 1.2x)
            if alimento_nombre in ALIMENTOS_LIMITE_ESTRICTO:
                limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 200)
            
            # Límites específicos por comida
            if meal_idx == 0 and alimento_nombre == 'tortilla_maiz':
                limite = min(limite, 180)
            elif meal_idx == 3 and alimento_nombre in ('arroz_blanco', 'arroz_integral'):
                limite = min(limite, 250)
            
            gramos_final = min(gramos_posibles, limite)
            
            minimo = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
            if gramos_final < minimo:
                continue
            
            # Evitar porciones muy pequeñas
            if gramos_final < 50:
                continue
            
            kcal = gramos_final * (alimento.get('kcal', 0) / 100)
            carbs_aportados = gramos_final * (densidad / 100)
            
            resultado[alimento_nombre] = gramos_final
            kcal_total += kcal
            carbs_restantes -= carbs_aportados
        
        return resultado, kcal_total
    
    @staticmethod
    def asignar_grasas(
        macro_grasa_g: float,
        grasa_aportada_por_proteina: float,
        lista_grasas: list,
        alimentos_usados_plan: set = None
    ) -> tuple[dict, float]:
        """
        FASE 3: Asigna grasas (ajuste fino).
        
        Returns:
            tuple: (dict resultado, float kcal_grasas)
        """
        alimentos_usados_plan = alimentos_usados_plan or set()
        resultado = {}
        kcal_total = 0.0
        
        grasa_restante = macro_grasa_g - grasa_aportada_por_proteina
        if grasa_restante <= 0:
            return resultado, kcal_total
        
        # Reordenar
        lista_ordenada = [a for a in lista_grasas if a not in alimentos_usados_plan]
        lista_usadas = [a for a in lista_grasas if a in alimentos_usados_plan]
        lista_final = lista_ordenada + lista_usadas
        
        for alimento_nombre in lista_final:
            alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
            densidad = alimento.get('grasa', 1)
            
            if densidad <= 0:
                continue
            
            gramos_posibles = grasa_restante / (densidad / 100)
            limite = LIMITES_DUROS_ALIMENTOS.get(alimento_nombre, 999)
            gramos_final = min(gramos_posibles, limite)
            
            minimo = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
            if gramos_final < minimo:
                continue
            
            kcal = gramos_final * (alimento.get('kcal', 0) / 100)
            grasa_aportada = gramos_final * (densidad / 100)
            
            resultado[alimento_nombre] = gramos_final
            kcal_total += kcal
            grasa_restante -= grasa_aportada
            break  # Normalmente una fuente de grasa es suficiente
        
        return resultado, kcal_total
    
    @staticmethod
    def insertar_vegetal_base(meal_idx: int) -> dict:
        """
        FASE 4: Inserta vegetal automático según comida.
        
        Returns:
            dict: {vegetal: gramos}
        """
        verduras = {
            0: {'berro': 80},        # Desayuno
            1: {'lechuga_romana': 150},  # Almuerzo
            2: {'brocoli': 200},     # Cena
        }
        return verduras.get(meal_idx, {})
    
    @staticmethod
    def validar_energetica(
        resultado: dict,
        kcal_objetivo: float,
        proteina_congelada: bool,
        tolerancia_pct: float = 0.03,
        lista_carbs: list = None,
        lista_grasas: list = None,
        lista_proteinas: list = None,
        macros_comida: dict = None,
        meal_idx: int = 0,
        alimentos_usados_plan: set = None
    ) -> dict:
        """
        FASE 5: Cierre energético estructurado con reintentos.
        
        Implementa estrategia progresiva para lograr desviación <= 5%:
        1. Ajuste lineal simple (carbs/grasas)
        2. Ajuste fino combinado
        3. Expandir/reducir proteína hasta +/-20%
        4. Agregar/remover alimentos
        
        Args:
            resultado: Dict con alimentos asignados
            kcal_objetivo: Calorías objetivo de la comida
            proteina_congelada: Si proteína es modificable en reintentos
            tolerancia_pct: Tolerancia máxima (default 3%, máximo soportado 5%)
            ... (otros parámetros para reintentos)
        
        Returns:
            dict: Resultado ajustado con desviación <= 5%
        """
        alimentos_usados_plan = alimentos_usados_plan or set()
        lista_carbs = lista_carbs or []
        lista_grasas = lista_grasas or []
        lista_proteinas = lista_proteinas or []
        macros_comida = macros_comida or {}
        
        def calcular_desviacion(alimentos_dict: dict, objetivo: float) -> float:
            """Calcula desviación % de kcal totales."""
            kcal_total = 0.0
            for ali_nombre, gramos in alimentos_dict.items():
                if ali_nombre in ALIMENTOS_BASE:
                    kcal_total += gramos * (ALIMENTOS_BASE[ali_nombre]['kcal'] / 100)
            return abs(kcal_total - objetivo) / max(objetivo, 1) * 100
        
        def calcular_kcal_total(alimentos_dict: dict) -> float:
            """Calcula kcal totales de un dict de alimentos."""
            kcal_total = 0.0
            for ali_nombre, gramos in alimentos_dict.items():
                if ali_nombre in ALIMENTOS_BASE:
                    kcal_total += gramos * (ALIMENTOS_BASE[ali_nombre]['kcal'] / 100)
            return kcal_total
        
        # ============================================================
        # EVALUACIÓN INICIAL
        # ============================================================
        kcal_actual = calcular_kcal_total(resultado)
        desviacion_inicial = calcular_desviacion(resultado, kcal_objetivo)
        
        # Si ya está dentro de tolerancia, retornar sin cambios
        if desviacion_inicial <= 0.05:  # 5% máximo
            return resultado
        
        # ============================================================
        # ESTRATEGIA 1: AJUSTE LINEAL SIMPLE
        # Reducir/aumentar carbs y grasas (flexibles)
        # ============================================================
        resultado_s1 = resultado.copy()
        diferencia = kcal_objetivo - kcal_actual
        
        # Intentar reducir carbs si está sobre-calórico
        if diferencia < 0:  # Sobre-calórico, reducir
            carbs_en_resultado = [a for a in resultado_s1 if a in CATEGORIAS.get('carbs', [])]
            if carbs_en_resultado:
                carb_ali = carbs_en_resultado[0]
                carb_data = ALIMENTOS_BASE.get(carb_ali, {})
                kcal_por_g = carb_data.get('kcal', 0) / 100
                
                if kcal_por_g > 0:
                    gramos_reducir = abs(diferencia) / kcal_por_g
                    nuevo_gramos = max(50, resultado_s1[carb_ali] - gramos_reducir)  # Mínimo 50g
                    
                    if nuevo_gramos >= 50:
                        resultado_s1[carb_ali] = nuevo_gramos
                        desviacion_s1 = calcular_desviacion(resultado_s1, kcal_objetivo)
                        if desviacion_s1 <= 0.05:
                            return resultado_s1
        
        # Intentar agregar carbs si está bajo-calórico
        elif diferencia > 0:
            carbs_en_resultado = [a for a in resultado_s1 if a in CATEGORIAS.get('carbs', [])]
            if carbs_en_resultado:
                carb_ali = carbs_en_resultado[0]
                carb_data = ALIMENTOS_BASE.get(carb_ali, {})
                kcal_por_g = carb_data.get('kcal', 0) / 100
                
                if kcal_por_g > 0:
                    gramos_agregar = diferencia / kcal_por_g
                    nuevo_gramos = resultado_s1[carb_ali] + gramos_agregar
                    limite = LIMITES_DUROS_ALIMENTOS.get(carb_ali, 999)
                    
                    if carb_ali in ALIMENTOS_LIMITE_ESTRICTO:
                        max_gramos = limite
                    else:
                        max_gramos = limite * 1.2
                    
                    if nuevo_gramos <= max_gramos:
                        resultado_s1[carb_ali] = nuevo_gramos
                        desviacion_s1 = calcular_desviacion(resultado_s1, kcal_objetivo)
                        if desviacion_s1 <= 0.05:
                            return resultado_s1
        
        # ============================================================
        # ESTRATEGIA 2: AJUSTE DE GRASAS (microajuste)
        # ============================================================
        resultado_s2 = resultado_s1.copy()
        diferencia = kcal_objetivo - calcular_kcal_total(resultado_s2)
        
        grasas_en_resultado = [a for a in resultado_s2 if a in CATEGORIAS.get('grasa', [])]
        if grasas_en_resultado and diferencia != 0:
            grasa_ali = grasas_en_resultado[0]
            grasa_data = ALIMENTOS_BASE.get(grasa_ali, {})
            kcal_por_g = grasa_data.get('kcal', 0) / 100
            
            if kcal_por_g > 0:
                gramos_ajuste = diferencia / kcal_por_g
                nuevo_gramos = resultado_s2[grasa_ali] + gramos_ajuste
                limite = LIMITES_DUROS_ALIMENTOS.get(grasa_ali, 999)
                
                if 0 < nuevo_gramos <= limite * 1.2:
                    resultado_s2[grasa_ali] = nuevo_gramos
                    desviacion_s2 = calcular_desviacion(resultado_s2, kcal_objetivo)
                    if desviacion_s2 <= 0.05:
                        return resultado_s2
        
        # ============================================================
        # ESTRATEGIA 3: EXPANDIR/REDUCIR PROTEÍNA
        # ============================================================
        resultado_s3 = resultado_s2.copy()
        diferencia = kcal_objetivo - calcular_kcal_total(resultado_s3)
        
        proteinas_en_resultado = [a for a in resultado_s3 if a in PROTEINAS_ESTRUCTURALES or a in PROTEINAS_MIXTAS]
        if proteinas_en_resultado:
            proteina_ali = proteinas_en_resultado[0]
            proteina_data = ALIMENTOS_BASE.get(proteina_ali, {})
            kcal_por_g = proteina_data.get('kcal', 0) / 100
            gramos_actual = resultado_s3[proteina_ali]
            limite_duro = LIMITES_DUROS_ALIMENTOS.get(proteina_ali, 999)
            
            if kcal_por_g > 0:
                # Intentar expandir (+20% máximo)
                if diferencia > 0:
                    gramos_ideal = gramos_actual + (diferencia / kcal_por_g)
                    gramos_max = min(gramos_actual * 1.2, limite_duro)
                    gramos_nuevo = min(gramos_ideal, gramos_max)
                    
                    if gramos_nuevo > gramos_actual:
                        resultado_s3[proteina_ali] = gramos_nuevo
                        desviacion_s3 = calcular_desviacion(resultado_s3, kcal_objetivo)
                        if desviacion_s3 <= 0.05:
                            return resultado_s3
                
                # Intentar reducir (-20% máximo)
                elif diferencia < 0:
                    gramos_ideal = gramos_actual + (diferencia / kcal_por_g)  # diferencia es negativo
                    gramos_min = max(gramos_actual * 0.8, 80)  # Mínimo 80g proteína
                    gramos_nuevo = max(gramos_ideal, gramos_min)
                    
                    if gramos_nuevo < gramos_actual:
                        resultado_s3[proteina_ali] = gramos_nuevo
                        desviacion_s3 = calcular_desviacion(resultado_s3, kcal_objetivo)
                        if desviacion_s3 <= 0.05:
                            return resultado_s3
        
        # ============================================================
        # ESTRATEGIA 4: AGREGAR SEGUNDO CARB O GRASA
        # ============================================================
        resultado_s4 = resultado_s3.copy()
        diferencia = kcal_objetivo - calcular_kcal_total(resultado_s4)
        
        if diferencia > 50:  # Si falta más de 50 kcal
            # Intentar agregar segundo carb
            carbs_actuales = [a for a in resultado_s4 if a in CATEGORIAS.get('carbs', [])]
            carbs_candidatos = [a for a in lista_carbs if a not in resultado_s4 and a not in alimentos_usados_plan]
            
            if carbs_candidatos and len(carbs_actuales) < 2:
                segundo_carb = carbs_candidatos[0]
                carb_data = ALIMENTOS_BASE.get(segundo_carb, {})
                kcal_por_g = carb_data.get('kcal', 0) / 100
                
                if kcal_por_g > 0:
                    gramos_carb = min(diferencia / kcal_por_g, 100)  # Máximo 100g nuevo carb
                    
                    if gramos_carb >= 30:  # Mínimo 30g para que valga la pena
                        resultado_s4[segundo_carb] = gramos_carb
                        desviacion_s4 = calcular_desviacion(resultado_s4, kcal_objetivo)
                        if desviacion_s4 <= 0.05:
                            return resultado_s4
            
            # Si no funciona, intentar segunda grasa
            grasas_actuales = [a for a in resultado_s4 if a in CATEGORIAS.get('grasa', [])]
            grasas_candidatos = [a for a in lista_grasas if a not in resultado_s4 and a not in alimentos_usados_plan]
            
            if grasas_candidatos and len(grasas_actuales) < 2:
                segunda_grasa = grasas_candidatos[0]
                resultado_s4[segunda_grasa] = 15
                desviacion_s4 = calcular_desviacion(resultado_s4, kcal_objetivo)
                if desviacion_s4 <= 0.05:
                    return resultado_s4
        
        # ============================================================
        # FALLBACK: Aceptar si está cerca (< 5%)
        # ============================================================
        desviacion_final = calcular_desviacion(resultado_s4, kcal_objetivo)
        if desviacion_final <= 0.05:  # 5% máximo
            return resultado_s4
        
        # ============================================================
        # ÚLTIMA OPORTUNIDAD: Usar resultado original si es mejor
        # ============================================================
        desviacion_original = calcular_desviacion(resultado, kcal_objetivo)
        if desviacion_original < desviacion_final:
            return resultado
        
        return resultado_s4


class CalculadorGramos:
    """#14: Calcula gramos de alimento por macro requerida (iterativo con residual tracking)."""
    
    @staticmethod
    def calcular_iterativo(
        macro_g: float,
        macro_tipo: str,
        lista_alimentos: list,
        meal_idx: int = 0,
        penalizados: set = None
    ) -> dict:
        """
        Asignación iterativa de macros a alimentos con tracking de residual.
        ✅ NUEVO: Respeta mínimos realistas por alimento (evita porciones como 17g avena)
        
        Patrón: INICIO MACRO -> macro_restante = objetivo -> ¿alimentos? -> siguiente -> calcular -> límite -> aportado
        -> macro_restante -= aportado -> ¿restante <= tolerancia? -> SÍ:SALIR | NO:siguiente
        
        Args:
            macro_g: gramos de macro objetivo (ej: 144g de proteína)
            macro_tipo: 'proteina', 'carbs', 'grasa'
            lista_alimentos: lista de nombres de alimentos para iteración
            meal_idx: índice de comida (0=desayuno, 1=comida, 2=cena)
            
        Returns:
            dict: {alimento_nombre: gramos_final, ...} con residual cerrado <= tolerancia (2g max)
        """
        penalizados = penalizados or set()
        resultado = {}
        macro_restante = macro_g
        tolerancia = 2.0  # g de macro permitido sin asignar (muy estricto)
        alimento_idx = 0
        max_iteraciones = len(lista_alimentos)
        
        # === INICIO MACRO ===
        while alimento_idx < max_iteraciones:
            # ¿hay alimentos disponibles?
            if not lista_alimentos or alimento_idx >= len(lista_alimentos):
                break
            
            # ¿macro_restante <= tolerancia? -> SALIR
            if macro_restante <= tolerancia:
                break
            
            # Tomar siguiente alimento
            alimento_nombre = lista_alimentos[alimento_idx]

            if alimento_nombre in penalizados:
                alimento_idx += 1
                continue

            alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
            densidad = alimento.get(macro_tipo, 1)
            
            if densidad <= 0:
                alimento_idx += 1
                continue
            
            # Calcular gramos necesarios
            gramos_posibles = macro_restante / (densidad / 100)
            
            # Aplicar límite por alimento
            limite = LIMITES_ALIMENTOS.get(alimento_nombre, 999)
            gramos_final = min(gramos_posibles, limite)
            
            # ✅ NUEVO: Aplicar MÍNIMO realista por alimento
            minimo_alimento = MINIMOS_POR_ALIMENTO.get(alimento_nombre, 0)
            
            # Si gramos_final < mínimo, SALTAR este alimento (no asignar porciones irracionales)
            if gramos_final < minimo_alimento:
                alimento_idx += 1
                continue
            
            # Validaciones especiales por alimento
            if alimento_nombre == 'salmon' and gramos_final < 100:
                # Salmon requiere mínimo 100g
                alimento_idx += 1
                continue
            
            # Evitar asignaciones muy pequeñas
            # Proteínas: mínimo 40g | Otros: mínimo 20g
            if macro_tipo == 'proteina':
                if gramos_final <= 40:
                    alimento_idx += 1
                    continue
            else:
                if gramos_final <= 20:
                    alimento_idx += 1
                    continue
            
            # Calcular macro_aportado
            macro_aportado = gramos_final * (densidad / 100)
            
            # macro_restante -= macro_aportado
            macro_restante -= macro_aportado
            
            # Guardar asignación
            resultado[alimento_nombre] = gramos_final
            
            # ✅ PROTEÍNAS: Permiten múltiples fuentes EN ALMUERZO
            # Almuerzo (meal_idx==1): máx 2 proteínas (ej: queso_panela 120g + pescado 80g)
            # Otros: solo 1 proteína por comida
            if macro_tipo == 'proteina':
                proteinas_count = len([a for a in resultado if a in CATEGORIAS.get('proteina', [])])
                
                if meal_idx == 1:  # Almuerzo
                    if proteinas_count >= 2:
                        break
                else:  # Desayuno, Comida, Cena: max 1 proteína
                    break
            
            # Siguiente alimento
            alimento_idx += 1
        
        return resultado

    @staticmethod
    def filtrar_menores_a_10g(resultado: dict, macro_tipo: str) -> dict:
        """Elimina alimentos por debajo de umbral mínimo y redistribuye kcal al anterior.
        Proteínas: mínimo 40g | Otros: mínimo 20g"""
        if not resultado:
            return resultado

        # Determinar umbral según tipo de macro
        umbral_minimo = 40 if macro_tipo == 'proteina' else 20

        alimentos_filtrados = {}
        alimentos_ordenados = list(resultado.items())
        kcal_acumuladas = 0.0

        for _, (alimento, gramos) in enumerate(alimentos_ordenados):
            if gramos > umbral_minimo:
                if kcal_acumuladas > 0 and alimentos_filtrados:
                    ultimo_alimento = list(alimentos_filtrados.keys())[-1]
                    dens_kcal = ALIMENTOS_BASE[ultimo_alimento]['kcal'] / 100
                    if dens_kcal > 0:
                        gramos_a_anadir = kcal_acumuladas / dens_kcal
                        limite = LIMITES_ALIMENTOS.get(ultimo_alimento, 999)
                        nuevo_total = alimentos_filtrados[ultimo_alimento] + gramos_a_anadir
                        if nuevo_total <= limite:
                            alimentos_filtrados[ultimo_alimento] = nuevo_total
                            kcal_acumuladas = 0.0
                alimentos_filtrados[alimento] = gramos
            else:
                kcal_perdidas = gramos * ALIMENTOS_BASE[alimento]['kcal'] / 100
                kcal_acumuladas += kcal_perdidas

        if kcal_acumuladas > 0 and alimentos_filtrados:
            ultimo_alimento = list(alimentos_filtrados.keys())[-1]
            dens_kcal = ALIMENTOS_BASE[ultimo_alimento]['kcal'] / 100
            if dens_kcal > 0:
                gramos_a_anadir = kcal_acumuladas / dens_kcal
                limite = LIMITES_ALIMENTOS.get(ultimo_alimento, 999)
                nuevo_total = alimentos_filtrados[ultimo_alimento] + gramos_a_anadir
                if nuevo_total <= limite:
                    alimentos_filtrados[ultimo_alimento] = nuevo_total

        return alimentos_filtrados
    
    @staticmethod
    def calcular(macro_g: float, alimento_nombre: str, macro_tipo: str) -> float:
        """
        Fallback: Calcula gramos simple para un alimento.
        gramos = macro_g / (densidad_alimento/100)
        macro_tipo: 'proteina', 'carbs', 'grasa'
        """
        alimento = ALIMENTOS_BASE.get(alimento_nombre, {})
        densidad = alimento.get(macro_tipo, 1)
        
        if densidad <= 0:
            return 0.0
        
        gramos = macro_g / (densidad / 100)
        return max(0, gramos)


# ============================================================================
# REAJUSTADOR AUTOMATICO DE PLANES
# ============================================================================

class ReajustadorPlan:
    """
    Sistema de reajuste automático para planes con desviación >5%.
    
    Permite hasta MAX_INTENTOS reajustes antes de declarar el plan inválido.
    Usa ValidadorEnergia.validar_y_ajustar internamente para máxima efectividad.
    """
    
    MAX_INTENTOS = 7  # Aumentado para mayor efectividad en planes difíciles
    
    @classmethod
    def reajustar_plan(cls, plan: dict) -> tuple[dict, bool, list[str]]:
        """
        Intenta reajustar el plan hasta MAX_INTENTOS veces.
        
        Args:
            plan: dict con las 4 comidas
            
        Returns:
            tuple: (plan_reajustado, es_valido, logs)
        """
        logs = []
        comidas = ['desayuno', 'almuerzo', 'comida', 'cena']
        meal_idx_map = {'desayuno': 0, 'almuerzo': 1, 'comida': 2, 'cena': 3}
        
        for intento in range(1, cls.MAX_INTENTOS + 1):
            # Identificar TODAS las comidas con desviación >5%
            comidas_problema = []
            for nombre in comidas:
                if nombre not in plan:
                    continue
                desv = plan[nombre].get('desviacion_pct', 0)
                if desv > 5:
                    comidas_problema.append((nombre, desv))
            
            # Si no hay problemas, el plan es válido
            if not comidas_problema:
                logs.append(f"[REAJUSTE] Intento {intento}: Plan válido")
                return plan, True, logs
            
            # Ordenar por desviación descendente
            comidas_problema.sort(key=lambda x: x[1], reverse=True)
            
            logs.append(f"[REAJUSTE] Intento {intento}: {len(comidas_problema)} comidas con desv >5%")
            
            # Ajustar TODAS las comidas problemáticas en este intento
            for peor_comida, peor_desviacion in comidas_problema:
                meal_idx = meal_idx_map.get(peor_comida, 0)
                kcal_objetivo = plan[peor_comida].get('kcal_objetivo', 0)
                
                if kcal_objetivo <= 0:
                    continue
                
                plan[peor_comida] = cls._reajustar_comida_agresivo(
                    plan[peor_comida],
                    meal_idx,
                    intento
                )
                
                # ENFORCE: Corregir límites post-reajuste
                plan[peor_comida] = cls._enforce_limites_duros(plan[peor_comida])
                
                nueva_desv = plan[peor_comida].get('desviacion_pct', 0)
                logs.append(f"         {peor_comida}: {peor_desviacion:.1f}% -> {nueva_desv:.1f}%")
        
        # Validar después de todos los intentos
        es_valido = all(
            plan.get(c, {}).get('desviacion_pct', 0) <= 5 
            for c in comidas if c in plan
        )
        
        if es_valido:
            logs.append(f"[REAJUSTE] Plan válido después de {cls.MAX_INTENTOS} intentos")
        else:
            desviaciones = {c: round(plan[c].get('desviacion_pct', 0), 1) for c in comidas if c in plan}
            logs.append(f"[REAJUSTE] FALLIDO: {desviaciones}")
        
        return plan, es_valido, logs
    
    @classmethod
    def _reajustar_comida_agresivo(cls, comida_dict: dict, meal_idx: int, intento: int) -> dict:
        """
        Reajuste agresivo usando múltiples estrategias.
        Intentos posteriores son más agresivos.
        """
        if 'alimentos' not in comida_dict or 'kcal_objetivo' not in comida_dict:
            return comida_dict
        
        kcal_objetivo = comida_dict['kcal_objetivo']
        
        def calcular_kcal(alimentos):
            total = 0.0
            for nombre, gramos in alimentos.items():
                if nombre in ALIMENTOS_BASE:
                    total += gramos * ALIMENTOS_BASE[nombre]['kcal'] / 100
            return total
        
        kcal_actual = calcular_kcal(comida_dict['alimentos'])
        diff_kcal = kcal_objetivo - kcal_actual
        desviacion = abs(diff_kcal) / max(kcal_objetivo, 1) * 100
        
        # Umbral dinámico según intento (más agresivo en intentos posteriores)
        umbral_kcal = max(30, 100 - (intento * 15))  # 85, 70, 55, 40, 25
        
        # ESTRATEGIA 1: Si faltan kcal significativas, agregar alimentos
        if diff_kcal > umbral_kcal:
            # Primero intentar carbs
            cls._agregar_alimento_emergencia(comida_dict, diff_kcal, meal_idx, 'carbs')
            
            # Recalcular
            kcal_actual = calcular_kcal(comida_dict['alimentos'])
            diff_kcal = kcal_objetivo - kcal_actual
            
            # En intentos posteriores (4+), también intentar grasas
            if intento >= 4 and diff_kcal > 30:
                cls._agregar_alimento_emergencia(comida_dict, diff_kcal, meal_idx, 'grasa')
        
        # ESTRATEGIA 2: Si sobran kcal, reducir
        elif diff_kcal < -umbral_kcal:
            cls._reducir_alimentos(comida_dict, abs(diff_kcal), meal_idx)
        
        # ESTRATEGIA 3: Usar ValidadorEnergia para ajuste fino
        comida_dict = ValidadorEnergia.validar_y_ajustar(
            comida_dict,
            kcal_objetivo,
            meal_idx=meal_idx
        )
        
        # ESTRATEGIA 4: En último intento, intentar forzar con cualquier alimento disponible
        kcal_actual = calcular_kcal(comida_dict['alimentos'])
        desviacion = abs(kcal_actual - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        if intento >= 4 and desviacion > 5:
            diff_kcal = kcal_objetivo - kcal_actual
            if diff_kcal > 20:
                # Intentar agregar cualquier cosa, respetando límites ESTRICTAMENTE
                # En intentos 5+, usar más opciones
                if intento >= 5:
                    opciones_extra = ['arroz_blanco', 'papa', 'camote', 'avena', 'pan_integral', 
                                     'frijoles', 'aguacate', 'nueces', 'banana']
                else:
                    opciones_extra = ['arroz_blanco', 'papa', 'avena', 'aguacate', 'nueces']
                
                for ali in opciones_extra:
                    if ali not in ALIMENTOS_BASE:
                        continue
                    
                    dens = ALIMENTOS_BASE[ali]['kcal'] / 100
                    limite_duro = LIMITES_DUROS_ALIMENTOS.get(ali, 200)
                    gramos_actual = comida_dict['alimentos'].get(ali, 0)
                    espacio_disponible = limite_duro - gramos_actual
                    
                    if espacio_disponible < 30:
                        continue
                    
                    gramos_agregar = min(diff_kcal / dens, espacio_disponible * 0.95)  # 95% del límite
                    nuevos_gramos = gramos_actual + gramos_agregar
                    
                    minimo = MINIMOS_POR_ALIMENTO.get(ali, 30)
                    if nuevos_gramos >= minimo and nuevos_gramos <= limite_duro:
                        comida_dict['alimentos'][ali] = nuevos_gramos
                        # Recalcular para ver si necesitamos más
                        kcal_actual = calcular_kcal(comida_dict['alimentos'])
                        diff_kcal = kcal_objetivo - kcal_actual
                        if diff_kcal < 20:
                            break
            elif diff_kcal < -20:
                # Forzar reducción
                cls._reducir_alimentos(comida_dict, abs(diff_kcal) * 1.2, meal_idx)
            
            # Recalcular final
            comida_dict['kcal_real'] = calcular_kcal(comida_dict['alimentos'])
            comida_dict['desviacion_pct'] = abs(comida_dict['kcal_real'] - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        return comida_dict
    
    @classmethod
    def _agregar_alimento_emergencia(cls, comida_dict: dict, kcal_faltantes: float, meal_idx: int, tipo: str):
        """
        Agrega un alimento de emergencia para cubrir kcal faltantes.
        """
        # Listas de opciones por tipo
        if tipo == 'carbs':
            opciones = ['arroz_blanco', 'arroz_integral', 'papa', 'camote', 'avena', 'pan_integral']
        elif tipo == 'grasa':
            opciones = ['aguacate', 'nueces', 'almendras', 'aceite_de_oliva']
        else:
            opciones = ['arroz_blanco']
        
        for nombre in opciones:
            if nombre not in ALIMENTOS_BASE:
                continue
            
            dens = ALIMENTOS_BASE[nombre]['kcal'] / 100
            if dens <= 0:
                continue
            
            # Ver si ya existe en la comida
            gramos_actual = comida_dict['alimentos'].get(nombre, 0)
            
            # Calcular gramos necesarios
            gramos_necesarios = kcal_faltantes / dens
            
            # Respetar límites ESTRICTOS (sin margen de 1.2x)
            limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 999)
            limite_max = limite_duro  # SIN multiplicador
            
            # Cuánto espacio hay
            espacio = limite_max - gramos_actual
            
            if espacio > 30:  # Solo si hay espacio significativo
                gramos_agregar = min(gramos_necesarios, espacio)
                nuevos_gramos = gramos_actual + gramos_agregar
                
                # Respetar mínimos
                minimo = MINIMOS_POR_ALIMENTO.get(nombre, 40)
                if nuevos_gramos >= minimo:
                    comida_dict['alimentos'][nombre] = nuevos_gramos
                    return
    
    @classmethod
    def _reducir_alimentos(cls, comida_dict: dict, kcal_sobrantes: float, meal_idx: int):
        """
        Reduce alimentos para eliminar kcal sobrantes.
        Prioriza reducir carbohidratos, luego grasas.
        """
        carbs_set = set(['arroz_blanco', 'arroz_integral', 'papa', 'camote', 'avena', 
                        'pan_integral', 'tortilla_maiz', 'frijoles'])
        grasas_set = set(['aguacate', 'nueces', 'almendras', 'aceite_de_oliva', 'mantequilla_mani'])
        
        restante = kcal_sobrantes
        
        # Reducir carbohidratos primero
        for nombre in list(comida_dict['alimentos'].keys()):
            if restante <= 10:
                break
            if nombre not in carbs_set:
                continue
            if nombre not in ALIMENTOS_BASE:
                continue
            
            gramos_actual = comida_dict['alimentos'][nombre]
            dens = ALIMENTOS_BASE[nombre]['kcal'] / 100
            if dens <= 0:
                continue
            
            gramos_a_quitar = restante / dens
            minimo = MINIMOS_POR_ALIMENTO.get(nombre, 40)
            
            nuevo_g = max(minimo, gramos_actual - gramos_a_quitar)
            reduccion_real = gramos_actual - nuevo_g
            
            if reduccion_real > 0:
                comida_dict['alimentos'][nombre] = nuevo_g
                restante -= reduccion_real * dens
        
        # Si aún sobra, reducir grasas
        if restante > 10:
            for nombre in list(comida_dict['alimentos'].keys()):
                if restante <= 10:
                    break
                if nombre not in grasas_set:
                    continue
                if nombre not in ALIMENTOS_BASE:
                    continue
                
                gramos_actual = comida_dict['alimentos'][nombre]
                dens = ALIMENTOS_BASE[nombre]['kcal'] / 100
                if dens <= 0:
                    continue
                
                gramos_a_quitar = restante / dens
                minimo = MINIMOS_POR_ALIMENTO.get(nombre, 20)
                
                nuevo_g = max(minimo, gramos_actual - gramos_a_quitar)
                reduccion_real = gramos_actual - nuevo_g
                
                if reduccion_real > 0:
                    comida_dict['alimentos'][nombre] = nuevo_g
                    restante -= reduccion_real * dens

    @classmethod
    def _enforce_limites_duros(cls, comida_dict: dict) -> dict:
        """
        Garantiza que ningún alimento exceda su límite duro * 1.2x.
        Si excede, recorta al límite máximo permitido.
        """
        if 'alimentos' not in comida_dict:
            return comida_dict
        
        FACTOR_MAXIMO = 1.2
        
        for nombre, gramos in list(comida_dict['alimentos'].items()):
            if nombre not in ALIMENTOS_BASE:
                continue
            
            limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 999)
            limite_maximo = limite_duro * FACTOR_MAXIMO
            
            if gramos > limite_maximo:
                comida_dict['alimentos'][nombre] = limite_maximo
        
        # Recalcular kcal_real y desviación después de enforce
        kcal_objetivo = comida_dict.get('kcal_objetivo', 1)
        kcal_real = sum(
            g * ALIMENTOS_BASE[n]['kcal'] / 100 
            for n, g in comida_dict['alimentos'].items() 
            if n in ALIMENTOS_BASE
        )
        comida_dict['kcal_real'] = kcal_real
        comida_dict['desviacion_pct'] = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        return comida_dict


class ValidadorEnergia:
    """#15: Valida y ajusta por energía (cierre kcal). ENFORCEMENT: deviation must be <= 5%"""
    
    @staticmethod
    def _obtener_limite_maximo(alimento: str) -> float:
        """
        Obtiene el límite máximo para un alimento.
        Límite duro * 1.2x (máximo permitido, nunca más)
        """
        limite_duro = LIMITES_DUROS_ALIMENTOS.get(alimento, 999)
        return limite_duro * 1.2
    
    @staticmethod
    def _redistribuir_kcals_respetando_limites(comida_dict: dict, kcal_a_redistribuir: float) -> None:
        """
        Redistribuye calorías a alimentos respetando límites duros (máx 1.2x).
        Nunca expande límites más allá de 1.2x del límite duro.
        """
        if kcal_a_redistribuir <= 0 or not comida_dict['alimentos']:
            return
        
        # Buscar alimentos que pueden crecer sin exceder límite duro * 1.2
        for nombre in sorted(comida_dict['alimentos'].keys(), key=lambda n: comida_dict['alimentos'][n], reverse=True):
            if nombre not in ALIMENTOS_BASE:
                continue
            
            gramos_actual = comida_dict['alimentos'][nombre]
            limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 999)
            # Frijoles: límite ESTRICTO sin expansión (200g máximo, sin 1.2x)
            if nombre in ALIMENTOS_LIMITE_ESTRICTO:
                limite_maximo = limite_duro  # SIN expansión
            else:
                limite_maximo = limite_duro * 1.2  # Máximo 1.2x expansión
            espacio_disponible = limite_maximo - gramos_actual
            
            if espacio_disponible > 0:
                dens = ALIMENTOS_BASE[nombre]['kcal'] / 100
                if dens > 0:
                    gramos_que_caben = espacio_disponible
                    kcal_que_caben = gramos_que_caben * dens
                    
                    if kcal_que_caben >= kcal_a_redistribuir:
                        # Este alimento puede asumir todo
                        delta_g = kcal_a_redistribuir / dens
                        comida_dict['alimentos'][nombre] = min(
                            comida_dict['alimentos'][nombre] + delta_g,
                            limite_maximo
                        )
                        return
                    else:
                        # Este alimento toma lo que puede
                        comida_dict['alimentos'][nombre] = limite_maximo
                        kcal_a_redistribuir -= kcal_que_caben
    
    @staticmethod
    def _obtener_factor_limite_dinamico(iteracion: int, max_iteraciones: int) -> float:
        """
        Relaja límites conforme avanzan iteraciones para favorecer convergencia.
        MÁXIMO: 1.2x (prohibido exceder)
        - Iteraciones iniciales (0-50): 1.05x
        - Fase intermedia (50-100): 1.10x
        - Fase final (100+): 1.20x (tope máximo)
        """
        if iteracion < 50:
            return 1.05   # Muy estricto (iteraciones iniciales)
        elif iteracion < 100:
            return 1.10   # Moderado
        else:
            return 1.20   # Máximo (últimas iteraciones)
    
    @staticmethod
    def _redistribuir_kcals_respetando_limites_v2(comida_dict: dict, kcal_a_redistribuir: float, alimentos_base: dict = None) -> bool:
        """
        Redistribuye calorías respetando límites duros (máx 1.2x).
        
        FASE 1: Carbohidratos densos (arroz, papa, camote) - límite duro * 1.2
        FASE 1.5: Carbohidratos alternativos (avena, tortilla, pan) - límite duro * 1.2
        FASE 2: Verduras (casi sin límite real) - límite duro * 1.2
        FASE 3: Grasas - límite duro * 1.2
        FASE 4: Proteínas - límite duro * 1.2 (últimas iteraciones)
        FASE 5: Si nada funciona, retorna False
        
        Returns: True si se logró redistribuir, False si no se pudo
        """
        if kcal_a_redistribuir <= 0 or not comida_dict['alimentos']:
            return True
        
        if alimentos_base is None:
            alimentos_base = ALIMENTOS_BASE
        
        # FASE 1: Carbohidratos densos (límite duro * 1.2)
        carbs_densos = ['arroz_blanco', 'arroz_integral', 'papa', 'camote']
        for nombre in carbs_densos:
            if nombre in comida_dict['alimentos']:
                gramos_actual = comida_dict['alimentos'][nombre]
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 999)
                limite_maximo = limite_duro * 1.2
                espacio = max(0, limite_maximo - gramos_actual)
                
                if espacio > 0 and nombre in alimentos_base:
                    dens = alimentos_base[nombre]['kcal'] / 100
                    if dens > 0:
                        kcal_posibles = espacio * dens
                        if kcal_posibles >= kcal_a_redistribuir:
                            delta_g = kcal_a_redistribuir / dens
                            comida_dict['alimentos'][nombre] = min(
                                comida_dict['alimentos'][nombre] + delta_g,
                                limite_maximo
                            )
                            return True
                        else:
                            comida_dict['alimentos'][nombre] = limite_maximo
                            kcal_a_redistribuir -= kcal_posibles
        
        # FASE 1.5: Carbohidratos alternativos (límite duro * 1.2, excepto frijoles con límite estricto)
        carbs_alt = ['avena', 'pan_integral', 'tortilla_maiz', 'frijoles']
        for nombre in carbs_alt:
            if nombre in comida_dict['alimentos']:
                gramos_actual = comida_dict['alimentos'][nombre]
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 999)
                # Frijoles: límite ESTRICTO sin expansión (200g máximo, sin 1.2x)
                if nombre in ALIMENTOS_LIMITE_ESTRICTO:
                    limite_maximo = limite_duro  # SIN expansión
                else:
                    limite_maximo = limite_duro * 1.2
                espacio = max(0, limite_maximo - gramos_actual)
                
                if espacio > 0 and nombre in alimentos_base:
                    dens = alimentos_base[nombre]['kcal'] / 100
                    if dens > 0:
                        kcal_posibles = espacio * dens
                        if kcal_posibles >= kcal_a_redistribuir:
                            delta_g = kcal_a_redistribuir / dens
                            comida_dict['alimentos'][nombre] = min(
                                comida_dict['alimentos'][nombre] + delta_g,
                                limite_maximo
                            )
                            return True
                        else:
                            comida_dict['alimentos'][nombre] = limite_maximo
                            kcal_a_redistribuir -= kcal_posibles
        
        # FASE 2: Verduras (límite duro * 1.2)
        verduras = ['brocoli', 'espinaca', 'calabacita', 'champiñones', 'coliflor']
        for nombre in verduras:
            if nombre in comida_dict['alimentos']:
                gramos_actual = comida_dict['alimentos'][nombre]
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 300)  # Verduras: límite por defecto 300g
                limite_maximo = limite_duro * 1.2
                espacio = max(0, limite_maximo - gramos_actual)
                
                if espacio > 0 and nombre in alimentos_base:
                    dens = alimentos_base[nombre]['kcal'] / 100
                    if dens > 0:
                        kcal_posibles = espacio * dens
                        if kcal_posibles >= kcal_a_redistribuir:
                            delta_g = kcal_a_redistribuir / dens
                            comida_dict['alimentos'][nombre] = min(
                                comida_dict['alimentos'][nombre] + delta_g,
                                limite_maximo
                            )
                            return True
                        else:
                            comida_dict['alimentos'][nombre] = limite_maximo
                            kcal_a_redistribuir -= kcal_posibles
        
        # FASE 3: Grasas (límite duro * 1.2)
        grasas = ['aguacate', 'nueces', 'almendras', 'aceite_de_oliva', 'mantequilla_mani']
        for nombre in grasas:
            if nombre in comida_dict['alimentos']:
                gramos_actual = comida_dict['alimentos'][nombre]
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 50)
                limite_maximo = limite_duro * 1.2
                espacio = max(0, limite_maximo - gramos_actual)
                
                if espacio > 0 and nombre in alimentos_base:
                    dens = alimentos_base[nombre]['kcal'] / 100
                    if dens > 0:
                        kcal_posibles = espacio * dens
                        if kcal_posibles >= kcal_a_redistribuir:
                            delta_g = kcal_a_redistribuir / dens
                            comida_dict['alimentos'][nombre] = min(
                                comida_dict['alimentos'][nombre] + delta_g,
                                limite_maximo
                            )
                            return True
                        else:
                            comida_dict['alimentos'][nombre] = limite_maximo
                            kcal_a_redistribuir -= kcal_posibles
        
        # FASE 4: Proteínas (límite duro * 1.2)
        proteinas = ['pechuga_de_pollo', 'carne_magra_res', 'pescado_blanco', 'salmon', 'claras_huevo']
        for nombre in proteinas:
            if nombre in comida_dict['alimentos']:
                gramos_actual = comida_dict['alimentos'][nombre]
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(nombre, 200)
                limite_maximo = limite_duro * 1.2
                espacio = max(0, limite_maximo - gramos_actual)
                
                if espacio > 0 and nombre in alimentos_base:
                    dens = alimentos_base[nombre]['kcal'] / 100
                    if dens > 0:
                        kcal_posibles = espacio * dens
                        if kcal_posibles >= kcal_a_redistribuir:
                            delta_g = kcal_a_redistribuir / dens
                            comida_dict['alimentos'][nombre] = min(
                                comida_dict['alimentos'][nombre] + delta_g,
                                limite_maximo
                            )
                            return True
                        else:
                            comida_dict['alimentos'][nombre] = limite_maximo
                            kcal_a_redistribuir -= kcal_posibles
        
        # FASE 5: Si nada funcionó
        return False
    
    @staticmethod
    def validar_y_ajustar(comida_dict: dict, kcal_objetivo: float, meal_idx: int = -1) -> dict:
        """
        Valida energía y ajusta si es necesario para mantener desviación <= 5%.
        meal_idx: índice de comida (0=desayuno, 1=almuerzo, 2=comida, 3=cena)
        Comida y cena usarán 100 iteraciones; otras 50.
        """
        def calcular_kcal(comida):
            total = 0.0
            for nombre, gramos in comida['alimentos'].items():
                if nombre not in ALIMENTOS_BASE:
                    continue
                total += gramos * ALIMENTOS_BASE[nombre]['kcal'] / 100
            return total

        # Calcular kcal inicial
        kcal_real = calcular_kcal(comida_dict)
        desviacion_pct = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        comida_dict['kcal_real'] = kcal_real
        comida_dict['desviacion_pct'] = desviacion_pct
        
        # Si ya está bien (≤5%), PERO AÚN eliminar residuales <15g
        if desviacion_pct > 5:
            # Ajuste: almuerzo y comida necesitan más iteraciones para garantizar ≤5%
            max_iteraciones = 150 if meal_idx >= 1 else 100  # almuerzo (1) y comida (2) = 150 para garantizar <5%
            for iteracion in range(max_iteraciones):
                kcal_real = calcular_kcal(comida_dict)
                desviacion_pct = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
                
                comida_dict['kcal_real'] = kcal_real
                comida_dict['desviacion_pct'] = desviacion_pct
                
                if desviacion_pct <= 5:
                    break
                
                diff_kcal = kcal_objetivo - kcal_real
                ajustado = False
                
                # FASE 1: Carbos con límites estructur basado en meal_idx
                for carb in ['arroz_blanco', 'arroz_integral', 'papa', 'camote', 'pan_integral', 'avena', 'tortilla_maiz', 'banana', 'frijoles']:
                    if carb not in comida_dict['alimentos'] or carb not in ALIMENTOS_BASE:
                        continue
                    dens = ALIMENTOS_BASE[carb]['kcal'] / 100
                    if dens <= 0:
                        continue
                    delta_g = diff_kcal / dens
                    nuevo_g = comida_dict['alimentos'][carb] + delta_g
                    # Usar factor dinámico según progreso de iteraciones
                    factor_dinamico = ValidadorEnergia._obtener_factor_limite_dinamico(iteracion, max_iteraciones)
                    limite = LIMITES_ALIMENTOS.get(carb, 999) * factor_dinamico
                    if 0 <= nuevo_g <= limite:
                        comida_dict['alimentos'][carb] = nuevo_g
                        ajustado = True
                        break
                
                # FASE 1.5: Verduras (casi sin límite, perfectas para residuales)
                if not ajustado:
                    for verdura in ['brocoli', 'espinaca', 'calabacita', 'champiñones', 'coliflor']:
                        if verdura not in comida_dict['alimentos'] or verdura not in ALIMENTOS_BASE:
                            continue
                        dens = ALIMENTOS_BASE[verdura]['kcal'] / 100
                        if dens <= 0:
                            continue
                        # Verduras tienen mucho espacio, permitir crecer bastante
                        delta_g = diff_kcal / dens
                        nuevo_g = comida_dict['alimentos'][verdura] + delta_g
                        # Verduras pueden crecer mucho más en almuerzo y comida
                        if meal_idx >= 1:  # almuerzo y comida
                            limite = LIMITES_ALIMENTOS.get(verdura, 999) * 3.5
                        else:
                            limite = LIMITES_ALIMENTOS.get(verdura, 999) * 2.0
                        if 0 <= nuevo_g <= limite:
                            comida_dict['alimentos'][verdura] = nuevo_g
                            ajustado = True
                            break
                
                # FASE 2: Grasas
                if not ajustado:
                    # ✅ mantequilla_mani SOLO en almuerzo (meal_idx == 1)
                    grasas_permitidas = ['aceite_de_oliva', 'aguacate', 'nueces', 'almendras']
                    if meal_idx == 1:
                        grasas_permitidas.append('mantequilla_mani')
                    
                    for grasa in grasas_permitidas:
                        if grasa not in comida_dict['alimentos'] or grasa not in ALIMENTOS_BASE:
                            continue
                        dens = ALIMENTOS_BASE[grasa]['kcal'] / 100
                        if dens <= 0:
                            continue
                        delta_g = diff_kcal / dens
                        nuevo_g = comida_dict['alimentos'][grasa] + delta_g
                        # Usar factor dinámico según progreso de iteraciones
                        factor_dinamico = ValidadorEnergia._obtener_factor_limite_dinamico(iteracion, max_iteraciones)
                        limite = LIMITES_ALIMENTOS.get(grasa, 999) * factor_dinamico
                        if 0 <= nuevo_g <= limite:
                            comida_dict['alimentos'][grasa] = nuevo_g
                            ajustado = True
                            break
                
                # FASE 3: Proteínas - más flexible en almuerzo y comida
                if not ajustado:
                    # En almuerzo y comida, proteínas más flexibles
                    prot_ajustables = ['pechuga_de_pollo', 'carne_magra_res', 'pescado_blanco', 'salmon', 'claras_huevo', 'huevo']
                    # En iteraciones posteriores, permitir también proteina_suero en almuerzo y comida
                    if iteracion >= 15 and meal_idx >= 1:
                        prot_ajustables.append('proteina_suero')
                    
                    for prot in prot_ajustables:
                        if prot not in comida_dict['alimentos'] or prot not in ALIMENTOS_BASE:
                            continue
                        dens = ALIMENTOS_BASE[prot]['kcal'] / 100
                        if dens <= 0:
                            continue
                        delta_g = diff_kcal / dens
                        nuevo_g = comida_dict['alimentos'][prot] + delta_g
                        # Usar factor dinámico según progreso de iteraciones
                        factor_dinamico = ValidadorEnergia._obtener_factor_limite_dinamico(iteracion, max_iteraciones)
                        limite = LIMITES_ALIMENTOS.get(prot, 999) * factor_dinamico
                        if 0 <= nuevo_g <= limite:
                            comida_dict['alimentos'][prot] = nuevo_g
                            ajustado = True
                            break
                
                # FASE 4: Forzar ajuste si nada funcionó
                if not ajustado:
                    disponibles = {n: ALIMENTOS_BASE[n]['kcal']/100 for n, g in comida_dict['alimentos'].items() if n in ALIMENTOS_BASE and g > 0}
                    if disponibles:
                        elem = max(disponibles.items(), key=lambda x: x[1])[0] if diff_kcal > 0 else min(disponibles.items(), key=lambda x: x[1])[0]
                        dens = disponibles[elem]
                        delta_g = diff_kcal / dens * 0.75
                        nuevo_g = comida_dict['alimentos'][elem] + delta_g
                        comida_dict['alimentos'][elem] = max(0, min(nuevo_g, LIMITES_ALIMENTOS.get(elem, 999) * 1.2))
        
        comida_dict['kcal_real'] = calcular_kcal(comida_dict)
        comida_dict['desviacion_pct'] = abs(comida_dict['kcal_real'] - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        # ✅ FASE 5: ELIMINACIÓN DE RESIDUALES - Si hay alimentos <15g, eliminarlos y revalidar
        alimentos_residuales = [(n, g) for n, g in comida_dict['alimentos'].items() if 0 < g < 15]
        
        if alimentos_residuales:
            # Sumar kcal de residuales
            kcal_residuales = sum(g * ALIMENTOS_BASE[n]['kcal'] / 100 for n, g in alimentos_residuales if n in ALIMENTOS_BASE)
            
            # Eliminar residuales
            for nombre, _ in alimentos_residuales:
                del comida_dict['alimentos'][nombre]
            
            # ✅ Redistribuir kcal respetando límites de alimentos (evita brocoli 724g)
            ValidadorEnergia._redistribuir_kcals_respetando_limites(comida_dict, kcal_residuales)
            
            # Revalidar para asegurar que sigue siendo ≤5%
            for _ in range(5):
                kcal_real = calcular_kcal(comida_dict)
                desviacion_pct = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
                
                comida_dict['kcal_real'] = kcal_real
                comida_dict['desviacion_pct'] = desviacion_pct
                
                if desviacion_pct <= 5:
                    break
                
                # Mini-ajuste si todavía está fuera - respetando límites
                diff = kcal_objetivo - kcal_real
                if diff != 0:
                    ValidadorEnergia._redistribuir_kcals_respetando_limites(comida_dict, diff * 0.5)
        
        comida_dict['kcal_real'] = calcular_kcal(comida_dict)
        comida_dict['desviacion_pct'] = abs(comida_dict['kcal_real'] - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        # ✅ FILTRADO DE MÍNIMOS REALISTAS: Eliminar alimentos debajo de su mínimo práctico
        # (ej: avena 17g no es realista, debe ser ≥40g o no existir)
        alimentos_bajo_minimo = []
        for nombre, gramos in comida_dict['alimentos'].items():
            if nombre not in ALIMENTOS_BASE:
                continue
            minimo = MINIMOS_POR_ALIMENTO.get(nombre, 0)
            if 0 < gramos < minimo:
                alimentos_bajo_minimo.append((nombre, gramos))
        
        if alimentos_bajo_minimo:
            # Sumar kcals de alimentos a eliminar
            kcal_a_redistribuir = sum(
                g * ALIMENTOS_BASE[n]['kcal'] / 100 
                for n, g in alimentos_bajo_minimo 
                if n in ALIMENTOS_BASE
            )
            
            # Eliminar alimentos bajo mínimo
            for nombre, _ in alimentos_bajo_minimo:
                del comida_dict['alimentos'][nombre]
            
            # ✅ Redistribuir respetando límites
            if kcal_a_redistribuir > 0:
                ValidadorEnergia._redistribuir_kcals_respetando_limites(comida_dict, kcal_a_redistribuir)
            
            # Revalidar desviación después de redistribución
            comida_dict['kcal_real'] = calcular_kcal(comida_dict)
            comida_dict['desviacion_pct'] = abs(comida_dict['kcal_real'] - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        # ✅ CAP FINAL: Asegurar que TODOS los alimentos respeten sus límites máximos (máx 1.2x)
        # (nunca permite más de límite_duro * 1.2)
        for nombre in list(comida_dict['alimentos'].keys()):
            if nombre not in ALIMENTOS_BASE:
                continue
            limite_maximo = ValidadorEnergia._obtener_limite_maximo(nombre)
            gramos_actual = comida_dict['alimentos'][nombre]
            if gramos_actual > limite_maximo:
                # Capear al límite máximo y redistribuir kcals excedentes
                kcal_excedentes = (gramos_actual - limite_maximo) * ALIMENTOS_BASE[nombre]['kcal'] / 100
                comida_dict['alimentos'][nombre] = limite_maximo
                # Intentar redistribuir excedentes
                if kcal_excedentes > 0:
                    ValidadorEnergia._redistribuir_kcals_respetando_limites(comida_dict, kcal_excedentes)
        
        # Recalcular después del cap final
        comida_dict['kcal_real'] = calcular_kcal(comida_dict)
        comida_dict['desviacion_pct'] = abs(comida_dict['kcal_real'] - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        return comida_dict


class ConstructorPlan:
    """
    ⚠️ DEPRECATED: Usar ConstructorPlanNuevo en su lugar.
    
    Esta clase usa la arquitectura antigua (no es 100% determinista).
    Se mantiene solo para compatibilidad con tests existentes.
    """
    
    @staticmethod
    def _ajustar_carbs_por_densidad(carbs_alimentos: dict, meal_idx: int) -> dict:
        """Aplica reglas relacionadas con densidad de carbohidratos.

        - Si cualquier arroz supera 300g, se divide en dos fuentes (arroz 250g + segundo carb).
        - Esta función se puede ampliar más adelante para umbrales de cena u otros ajustes.
        """
        for arroz in ('arroz_blanco', 'arroz_integral'):
            gramos = carbs_alimentos.get(arroz, 0)
            if gramos > 300:
                # dividir: dejar 250g de arroz y convertir el sobrante en otra fuente carb
                exceso = gramos - 250
                carbs_alimentos[arroz] = 250
                # elegir fuente alternativa dependiendo de disponibilidad y límites
                alternativas = ['papa', 'camote', 'pan_integral', 'avena', 'tortilla_maiz', 'frijoles', 'banana']
                dens_arroz = ALIMENTOS_BASE[arroz]['carbs'] / 100
                for alt in alternativas:
                    if alt == arroz:
                        continue
                    dens_alt = ALIMENTOS_BASE[alt]['carbs'] / 100
                    gramos_alt = exceso * dens_arroz / dens_alt
                    limite = LIMITES_ALIMENTOS.get(alt, 999)
                    if gramos_alt <= limite:
                        carbs_alimentos[alt] = carbs_alimentos.get(alt, 0) + gramos_alt
                        break
        # cena: umbral estricto para carbs densos
        if meal_idx == 2:
            threshold = 150
            for item in ('arroz_blanco', 'arroz_integral', 'papa', 'camote'):
                gramos = carbs_alimentos.get(item, 0)
                if gramos > threshold:
                    extra = gramos - threshold
                    carbs_alimentos[item] = threshold
                    # convertir extra a ‘brocoli’ como vegetal para no perder kcal
                    kcal_extra = extra * ALIMENTOS_BASE[item]['kcal'] / 100
                    veg_gramos = kcal_extra / (ALIMENTOS_BASE['brocoli']['kcal'] / 100)
                    carbs_alimentos['brocoli'] = carbs_alimentos.get('brocoli', 0) + veg_gramos
        return carbs_alimentos

    @staticmethod
    def construir(cliente: ClienteEvaluacion, gestor_rotacion=None) -> dict:
        """Construye plan con rotación de alimentos."""
        
        # Distribuir macros
        distribuidor = DistribuidorComidas()
        distribucion = distribuidor.distribuir(
            cliente.kcal_objetivo,
            cliente.proteina_g,
            cliente.grasa_g,
            cliente.carbs_g,
        )
        
        # Inicializar gestor de rotación si no se pasa
        if gestor_rotacion is None:
            gestor_rotacion = GestorRotacionAlimentos(cliente.id_cliente)
        
        plan = {}
        selector = SelectorAlimentos()
        calculador = CalculadorGramos()
        vegetales_bajas = ['brocoli', 'espinaca', 'calabacita', 'champiñones', 'coliflor']
        
        # ✅ REGISTRO DE ALIMENTOS USADOS EN ESTE PLAN (para penalizar grasas como almendras)
        alimentos_usados_plan = set()
        
        meal_idx = 0
        for nombre_comida, macros_comida in distribucion.items():
            # Obtener alimentos penalizados (del plan anterior)
            penalizados_hoy = gestor_rotacion.obtener_penalizados()
            
            # Seleccionar listas de alimentos (INCLUYENDO alimentos_usados_plan para penalización interna)
            proteinas_list = selector.seleccionar_lista('proteina', meal_idx, alimentos_usados_plan)
            carbs_list = selector.seleccionar_lista('carbs', meal_idx, alimentos_usados_plan)
            grasas_list = selector.seleccionar_lista('grasa', meal_idx, alimentos_usados_plan)
            
            # Calcular iterativo
            prot_alimentos = calculador.calcular_iterativo(
                macros_comida['proteina'],
                'proteina',
                proteinas_list,
                meal_idx,
                penalizados=penalizados_hoy
            )
            
            # Huevo en desayuno: máx 200g
            if meal_idx == 0 and 'huevo' in prot_alimentos:
                if prot_alimentos['huevo'] > 200:
                    exceso = prot_alimentos['huevo'] - 200
                    prot_alimentos['huevo'] = 200
                    prot_alimentos['claras_huevo'] = prot_alimentos.get('claras_huevo', 0) + exceso
            
            # Filtrar <10g
            prot_alimentos = calculador.filtrar_menores_a_10g(prot_alimentos, 'proteina')
            
            # Carbos
            carbs_alimentos = calculador.calcular_iterativo(
                macros_comida['carbs'],
                'carbs',
                carbs_list,
                meal_idx,
                penalizados=penalizados_hoy
            )
            carbs_alimentos = calculador.filtrar_menores_a_10g(carbs_alimentos, 'carbs')
            # ✅ PENALIZAR MÚLTIPLES FUENTES DE CARBS: Solo permitir una fuente de carbohidratos por comida
            if len(carbs_alimentos) > 1:
                # Mantener solo el primer alimento (el de mayor prioridad en la lista)
                primer_carb = list(carbs_alimentos.keys())[0]
                carbs_alimentos = {primer_carb: carbs_alimentos[primer_carb]}
            
            # Grasas
            grasa_alimentos = calculador.calcular_iterativo(
                macros_comida['grasa'],
                'grasa',
                grasas_list,
                meal_idx,
                penalizados=penalizados_hoy
            )
            grasa_alimentos = calculador.filtrar_menores_a_10g(grasa_alimentos, 'grasa')
            
            # Ajustar densidad carbs
            carbs_alimentos = ConstructorPlan._ajustar_carbs_por_densidad(carbs_alimentos, meal_idx)
            
            # Armar comida
            comida_dict = {
                'kcal_objetivo': macros_comida['kcal'],
                'macros_objetivo': {
                    'proteina': macros_comida['proteina'],
                    'carbs': macros_comida['carbs'],
                    'grasa': macros_comida['grasa'],
                },
                'alimentos': {},
                'kcal_real': 0,
                'desviacion_pct': 0,
            }
            
            # Agregar alimentos
            comida_dict['alimentos'].update(prot_alimentos)
            comida_dict['alimentos'].update(carbs_alimentos)
            comida_dict['alimentos'].update(grasa_alimentos)
            
            # Agregar vegetal
            vegetal_gramos = 120
            if cliente.objetivo.lower() == 'deficit':
                vegetal_gramos = 175
            elif cliente.objetivo.lower() == 'superavit':
                vegetal_gramos = 100
            if meal_idx == 2:
                vegetal_gramos += 50
            
            vegetal = vegetales_bajas[meal_idx % len(vegetales_bajas)]
            comida_dict['alimentos'][vegetal] = vegetal_gramos
            
            # Validar energía (cierre a ≤3%, pasando meal_idx para restricciones context-aware)
            comida_dict = ValidadorEnergia.validar_y_ajustar(comida_dict, macros_comida['kcal'], meal_idx=meal_idx)
            
            # Limpiar alimentos sin cantidad Y validar que existan
            comida_dict['alimentos'] = {
                nombre: gramos
                for nombre, gramos in comida_dict['alimentos'].items()
                if gramos > 0 and nombre in ALIMENTOS_BASE
            }
            
            # ✅ VALIDAR ANTES DE GUARDAR
            alimentos_invalidos = [
                nombre for nombre in comida_dict['alimentos'].keys()
                if nombre not in ALIMENTOS_BASE
            ]
            if alimentos_invalidos:
                print(f"⚠️ Alimentos inválidos removidos: {alimentos_invalidos}")
                comida_dict['alimentos'] = {
                    nombre: gramos
                    for nombre, gramos in comida_dict['alimentos'].items()
                    if nombre in ALIMENTOS_BASE
                }
            
            # ✅ GARANTIZAR QUE CADA COMIDA TENGA AL MENOS UNA PROTEÍNA SIGNIFICATIVA (>80g)
            proteinas_presentes = {
                nombre: gramos for nombre, gramos in comida_dict['alimentos'].items()
                if nombre in CATEGORIAS['proteina'] and gramos >= 80
            }
            
            if not proteinas_presentes:
                # Si no hay proteína significativa, agregar una forzadamente
                # Prioridad: en comida (meal_idx==2) usar alta densidad, en otros buscar disponible
                lista_prot = selector.seleccionar_lista('proteina', meal_idx)
                prot_encontrada = None
                
                # Buscar una proteína que ya tenga algo
                for prot in lista_prot:
                    if comida_dict['alimentos'].get(prot, 0) > 0:
                        prot_encontrada = prot
                        break
                
                # Si no hay, seleccionar la primera de la lista
                if not prot_encontrada:
                    prot_encontrada = lista_prot[0] if lista_prot else 'pechuga_de_pollo'
                
                # Asegurar mínimo 100g de proteína
                actual = comida_dict['alimentos'].get(prot_encontrada, 0)
                if actual < 100:
                    delta_g = 100 - actual
                    # Restar de carbs o grasas para mantener energía
                    for carb in ['arroz_blanco', 'arroz_integral', 'papa', 'camote']:
                        if carb in comida_dict['alimentos'] and comida_dict['alimentos'][carb] > delta_g:
                            comida_dict['alimentos'][carb] -= delta_g
                            comida_dict['alimentos'][prot_encontrada] = 100
                            # Revalidar energía
                            comida_dict = ValidadorEnergia.validar_y_ajustar(comida_dict, macros_comida['kcal'], meal_idx=meal_idx)
                            break
            
            # ✅ FILTRADO FINAL: Remover TODOS los alimentos con 0g
            comida_dict['alimentos'] = {
                nombre: gramos
                for nombre, gramos in comida_dict['alimentos'].items()
                if gramos > 0
            }
            
            # ✅ RASTREAR ALIMENTOS USADOS SOLO DESPUÉS DE FILTRADO FINAL (para evitar duplicados como pollo dos veces)
            alimentos_usados_plan.update(comida_dict['alimentos'].keys())
            
            plan[nombre_comida] = comida_dict
            meal_idx += 1
        
        return plan


# ============================================================================
# REDONDEO CLÍNICO PARA DESAYUNO
# ============================================================================

def _aplicar_redondeo_clinico_desayuno(comida_dict: dict) -> dict:
    """
    Aplica redondeo clínico SOLO para desayuno.
    
    Reglas de redondeo:
    - Proteínas: múltiplos de 5g
    - Carbohidratos: múltiplos de 10g
    - Grasas: múltiplos de 5g
    - Vegetales: múltiplos de 10g
    
    Si el redondeo genera desviación > 5%, el reajustador actuará normalmente.
    """
    if 'alimentos' not in comida_dict:
        return comida_dict
    
    # Clasificación de alimentos
    proteinas_set = {'huevo', 'claras_huevo', 'yogurt_griego_light', 'proteina_suero', 
                     'queso_panela', 'pechuga_de_pollo', 'carne_magra_res', 
                     'pescado_blanco', 'salmon'}
    
    carbs_set = {'arroz_blanco', 'arroz_integral', 'papa', 'camote', 'pan_integral', 
                 'avena', 'tortilla_maiz', 'frijoles', 'banana', 'platano'}
    
    grasas_set = {'aguacate', 'nueces', 'almendras', 'mantequilla_mani', 'aceite_de_oliva'}
    
    vegetales_set = {'brocoli', 'espinaca', 'lechuga_romana', 'pepino', 'tomate',
                     'zanahoria', 'calabaza', 'berro', 'col'}
    
    def redondear(valor, multiplo):
        """Redondea al múltiplo más cercano."""
        return round(valor / multiplo) * multiplo
    
    alimentos_redondeados = {}
    
    for nombre, gramos in comida_dict['alimentos'].items():
        if nombre in proteinas_set:
            gramos_redondeados = redondear(gramos, 5)
        elif nombre in carbs_set:
            gramos_redondeados = redondear(gramos, 10)
        elif nombre in grasas_set:
            gramos_redondeados = redondear(gramos, 5)
        elif nombre in vegetales_set:
            gramos_redondeados = redondear(gramos, 10)
        else:
            # Otros alimentos: múltiplos de 5g por defecto
            gramos_redondeados = redondear(gramos, 5)
        
        # Asegurar mínimo de 0 (no negativos)
        gramos_redondeados = max(0, gramos_redondeados)
        
        # Solo incluir si hay cantidad significativa
        if gramos_redondeados > 0:
            alimentos_redondeados[nombre] = gramos_redondeados
    
    comida_dict['alimentos'] = alimentos_redondeados
    
    # Recalcular kcal_real y desviación después del redondeo
    if comida_dict['alimentos']:
        kcal_real = sum(
            g * ALIMENTOS_BASE.get(n, {}).get('kcal', 0) / 100
            for n, g in comida_dict['alimentos'].items()
        )
        kcal_objetivo = comida_dict.get('kcal_objetivo', 1)
        comida_dict['kcal_real'] = kcal_real
        comida_dict['desviacion_pct'] = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
    
    return comida_dict


# ============================================================================
# VALIDACIÓN FINAL: Limites estrictos por alimento
# ============================================================================

def _validar_limites_estrictos_por_plan(plan: dict) -> dict:
    """
    Valida que alimentos con límites estrictos no excedan máximo en plan diario.
    
    FRIJOLES: Máximo 400g total por plan (máximo ~200g por comida individual)
    Si se excede, redistribuye o reduce proporcionalmente.
    """
    # Contar frijoles totales
    frijoles_total = 0.0
    for nombre_comida, comida_data in plan.items():
        if 'alimentos' in comida_data and 'frijoles' in comida_data['alimentos']:
            frijoles_total += comida_data['alimentos']['frijoles']
    
    # LIMITE: Máximo 400g frijoles por plan (máximo ~200g x 2 comidas)
    LIMITE_FRIJOLES_PLAN = 400
    
    if frijoles_total > LIMITE_FRIJOLES_PLAN:
        # ⚠️ PENALIZACIÓN: Reduce frijoles proporcionalmente
        proporcion = LIMITE_FRIJOLES_PLAN / frijoles_total
        
        for nombre_comida, comida_data in plan.items():
            if 'alimentos' in comida_data and 'frijoles' in comida_data['alimentos']:
                frijoles_actual = comida_data['alimentos']['frijoles']
                frijoles_nuevo = frijoles_actual * proporcion
                
                # Asegurar que no exceda 200g en ninguna comida
                frijoles_nuevo = min(frijoles_nuevo, 200)
                
                comida_data['alimentos']['frijoles'] = frijoles_nuevo
                
                # Recalcular kcal_real con los nuevos gramos
                kcal_real = 0.0
                for ali_nombre, gramos in comida_data['alimentos'].items():
                    if ali_nombre in ALIMENTOS_BASE:
                        kcal_real += gramos * (ALIMENTOS_BASE[ali_nombre]['kcal'] / 100)
                
                comida_data['kcal_real'] = kcal_real
                comida_data['desviacion_pct'] = abs(kcal_real - comida_data['kcal_objetivo']) / max(comida_data['kcal_objetivo'], 1) * 100
    
    return plan


# ============================================================================
# #16B NUEVO CONSTRUCTOR: Flujo secuencial (Proteína → Carbs → Grasas)
# ============================================================================

class ConstructorPlanNuevo:
    """
    Nueva arquitectura: Construcción secuencial por macronutriente.
    
    Flujo:
    1. Distribuir macros por comida
    2. Para cada comida:
       a. Asignar PROTEÍNA (ESTRUCTURAL → CONGELADA)
       b. Asignar CARBS
       c. Asignar GRASAS
       d. Insertar VEGETAL BASE
       e. Validación energética (ajusta solo carbs/grasas)
    """
    
    @staticmethod
    def construir(cliente: ClienteEvaluacion, plan_numero: int = 1, directorio_planes: str = ".") -> dict:
        """
        Construye plan nutricional de forma COMPLETAMENTE DETERMINISTA con ROTACIÓN.
        
        🔑 CLAVE: Cada número de plan diferente = Rotación diferente de alimentos
        
        Esto permite:
        - Plan 1 (hoy): Rotación A
        - Plan 2 (en 3 semanas): Rotación B (diferente alimentos, mismo cliente)
        - Plan 3 (en 6 semanas): Rotación C (diferente alimentos, mismo cliente)
        
        Args:
            cliente: Instancia de ClienteEvaluacion con macros calculadas
            plan_numero: Número secuencial del plan para este cliente (1, 2, 3, ...). default=1
                         Viene de contar planes previos en BD + 1
        
        Returns:
            dict: Plan nutricional por comida con estructura:
                  {'desayuno': {...}, 'almuerzo': {...}, 'comida': {...}, 'cena': {...}}
                  
        Notas:
            - NO depende de estado persistente (gestores, bases de datos)
            - Rotación es determinista basada en plan_numero
            - Cada plan nuevo (incrementando plan_numero) genera alimentos diferentes
            - Estructura respeta GeneradorPDF (keys: kcal_objetivo, macros_objetivo, alimentos, kcal_real, desviacion_pct)
        """
        # 🎯 GENERAR SEED DETERMINISTA CON BLOQUE DE 4 SEMANAS
        # Sistema: Semanas 1-3 comparten seed_base (estructura idéntica)
        #         Semana 4 usa seed_variacion (ajuste leve)
        # El seed es completamente determinista: mismo cliente + mismas macros = mismo seed
        
        # Determinar bloque (1-3 = bloque 1, 4+ = bloque 2)
        bloque = 1 if plan_numero <= 3 else 2
        
        # Generar seeds bifurcados (base y variación)
        seed_base, seed_variacion = generar_seed_bloques(cliente, gym_id="default")
        
        # Elegir seed según bloque
        seed = seed_base if bloque == 1 else seed_variacion
        
        # Para micro-variación dentro de semanas 1-3 (±5% en gramos):
        # Usar plan_numero adicional para pequeñas variaciones
        micro_seed = generar_seed(cliente, semana=plan_numero, gym_id="default")
        
        # bloque_indice: Usa el número de bloque para rotación (no plan_numero)
        # Esto garantiza que semanas 1-3 sean idénticas estructuralmente
        bloque_indice = bloque  # 1 para semanas 1-3, 2 para semana 4
        
        # 🔄 AJUSTE CALÓRICO MENSUAL (solo si hay cambio de peso)
        kcal_objetivo_original = cliente.kcal_objetivo
        kcal_objetivo_para_usar = cliente.kcal_objetivo
        ajuste_aplicado = False
        
        # Cargar plan anterior del cliente
        plan_anterior = cargar_plan_anterior_cliente(cliente.id_cliente, directorio_planes)
        
        # Aplicar ajuste si corresponde (CAPA 2: AjusteCaloricoMensual independiente)
        kcal_objetivo_para_usar, ajuste_aplicado = AjusteCaloricoMensual.aplicar_ajuste(
            cliente_id=cliente.id_cliente,
            peso_actual=cliente.peso_kg,
            objetivo=cliente.objetivo,
            kcal_objetivo_base=kcal_objetivo_original,
            plan_anterior=plan_anterior,
            directorio_planes=directorio_planes
        )
        ajuste_desc = 'ajuste -5%' if (ajuste_aplicado and cliente.objetivo=='deficit') else ('ajuste +5%' if (ajuste_aplicado and cliente.objetivo=='superavit') else 'sin ajuste')
        print(f"  [AJUSTE] Kcal base {kcal_objetivo_original:.0f} -> final {kcal_objetivo_para_usar:.0f} ({ajuste_desc})")
        
        # CAPA 3a: DistribuidorComidas - usa kcal_objetivo_final
        # Recalcular macros si hubo ajuste
        if ajuste_aplicado:
            macros_finales = MotorNutricional.calcular_macros(cliente.peso_kg, kcal_objetivo_para_usar)
        else:
            macros_finales = {
                'proteina_g': cliente.proteina_g,
                'grasa_g': cliente.grasa_g,
                'carbs_g': cliente.carbs_g,
            }
        
        distribuidor = DistribuidorComidas()
        distribucion = distribuidor.distribuir(
            kcal_objetivo_para_usar,  # Usar kcal ajustadas
            macros_finales['proteina_g'],
            macros_finales['grasa_g'],
            macros_finales['carbs_g'],
        )
        
        # Inicializar herramientas
        selector = SelectorAlimentos()
        calculador_nuevo = CalculadorGramosNuevo()
        plan = {}
        alimentos_usados_plan = set()  # Penalización INTRA-PLAN (dentro de un mismo día)
        
        # Procesar cada comida
        for meal_idx, (nombre_comida, macros_comida) in enumerate(distribucion.items()):
            alimentos_dict = {}
            
            # FASE 1: PROTEÍNA (ESTRUCTURAL → CONGELADA)
            # Pasamos seed para rotación determinista + alimentos_usados_plan para penalización intra-plan
            lista_proteinas = selector.seleccionar_lista(
                'proteina', 
                meal_idx, 
                alimentos_usados=alimentos_usados_plan,
                seed=seed,
                plan_numero=plan_numero  # Rotación basada en plan_numero real (cada plan diferente)
            )
            
            proteinas_asignadas, kcal_proteina, proteina_congelada = (
                calculador_nuevo.asignar_proteina_estructural(
                    macros_comida['proteina'],
                    lista_proteinas,
                    meal_idx,
                    penalizados=set(),  # SIN penalizados globales (determinismo puro)
                    alimentos_usados_plan=alimentos_usados_plan
                )
            )
            
            if not proteina_congelada:
                print(f"⚠️ ADVERTENCIA: Proteína no congelada en {nombre_comida} (plan #{plan_numero})")
            
            alimentos_dict.update(proteinas_asignadas)
            alimentos_usados_plan.update(proteinas_asignadas.keys())
            
            # Calcular carbs/grasas aportadas por proteína
            carbs_desde_proteina = 0.0
            grasa_desde_proteina = 0.0
            
            for ali_nombre in proteinas_asignadas:
                ali_data = ALIMENTOS_BASE.get(ali_nombre, {})
                gramos = proteinas_asignadas[ali_nombre]
                carbs_desde_proteina += gramos * (ali_data.get('carbs', 0) / 100)
                grasa_desde_proteina += gramos * (ali_data.get('grasa', 0) / 100)
            
            # FASE 2: CARBS
            lista_carbs = selector.seleccionar_lista(
                'carbs',
                meal_idx,
                alimentos_usados=alimentos_usados_plan,
                seed=seed,
                plan_numero=plan_numero  # Rotación basada en plan_numero real (cada plan diferente)
            )
            
            carbs_asignados, kcal_carbs = calculador_nuevo.asignar_carbs(
                macros_comida['carbs'],
                carbs_desde_proteina,
                lista_carbs,
                meal_idx,
                alimentos_usados_plan=alimentos_usados_plan
            )
            
            alimentos_dict.update(carbs_asignados)
            alimentos_usados_plan.update(carbs_asignados.keys())
            
            # FASE 3: GRASAS
            lista_grasas = selector.seleccionar_lista(
                'grasa',
                meal_idx,
                alimentos_usados=alimentos_usados_plan,
                seed=seed,
                plan_numero=plan_numero  # Rotación basada en plan_numero real (cada plan diferente)
            )
            
            grasas_asignados, kcal_grasas = calculador_nuevo.asignar_grasas(
                macros_comida['grasa'],
                grasa_desde_proteina,
                lista_grasas,
                alimentos_usados_plan=alimentos_usados_plan
            )
            
            alimentos_dict.update(grasas_asignados)
            alimentos_usados_plan.update(grasas_asignados.keys())
            
            # FASE 4: VEGETAL BASE
            vegetal = calculador_nuevo.insertar_vegetal_base(meal_idx)
            alimentos_dict.update(vegetal)
            
            # FASE 5: VALIDACIÓN ENERGÉTICA CON REINTENTOS (4 estrategias para cerrar energía)
            alimentos_dict = calculador_nuevo.validar_energetica(
                alimentos_dict,
                macros_comida['kcal'],
                proteina_congelada=True,
                lista_carbs=lista_carbs,
                lista_grasas=lista_grasas,
                lista_proteinas=lista_proteinas,
                macros_comida=macros_comida,
                meal_idx=meal_idx,
                alimentos_usados_plan=alimentos_usados_plan
            )
            
            # CAPA 3c: ConstructorMealStructure - CONTRATO OBLIGATORIO
            # Garantiza que SIEMPRE existe kcal_objetivo
            comida_estructurada = ConstructorMealStructure.construir(
                nombre_comida=nombre_comida,
                kcal_objetivo=macros_comida['kcal'],  # ← Kcal POST-AJUSTE (NUNCA omitir)
                macros_objetivo={
                    'proteina': macros_comida['proteina'],
                    'carbs': macros_comida['carbs'],
                    'grasa': macros_comida['grasa'],
                },
                alimentos_dict=alimentos_dict,
                macros_comida=macros_comida
            )
            
            # ✅ REDONDEO CLÍNICO SOLO PARA DESAYUNO (meal_idx == 0)
            if meal_idx == 0:
                comida_estructurada = _aplicar_redondeo_clinico_desayuno(comida_estructurada)
            
            # ✅ VALIDACIÓN ENERGÉTICA FINAL: Forzar cierre a ≤5% si necesario
            if comida_estructurada.get('desviacion_pct', 0) > 5:
                comida_estructurada = ValidadorEnergia.validar_y_ajustar(
                    comida_estructurada,
                    macros_comida['kcal'],
                    meal_idx=meal_idx
                )
            
            plan[nombre_comida] = comida_estructurada
        
        # ✅ VALIDACIÓN FINAL: Limitar frijoles a máximo 400g total por plan (≤200g por comida)
        plan = _validar_limites_estrictos_por_plan(plan)
        
        # ✅ AGREGAR METADATOS PARA PRÓXIMO MES
        # Estos datos se guardarán en JSON para cargar el próximo mes
        plan['metadata_mes_anterior'] = {
            'peso_base_mes': cliente.peso_kg,
            'kcal_totales_mes': kcal_objetivo_para_usar,
            'kcal_totales_sin_ajuste': kcal_objetivo_original,
            'ajuste_aplicado': ajuste_aplicado,
            'version_motor': '1.0',  # Versión del motor nutricional
            'seed_base': seed_base,
            'seed_variacion': seed_variacion,
            'objetivo': cliente.objetivo,
            'fecha_plan': datetime.now().isoformat(),
        }
        
        # ============================================================
        # ENFORCE GLOBAL DE LÍMITES: Garantizar que ningún alimento exceda límites
        # ============================================================
        FACTOR_MAXIMO = 1.2
        for comida_nombre in ['desayuno', 'almuerzo', 'comida', 'cena']:
            if comida_nombre not in plan or 'alimentos' not in plan[comida_nombre]:
                continue
            
            for ali_nombre, gramos in list(plan[comida_nombre]['alimentos'].items()):
                if ali_nombre not in ALIMENTOS_BASE:
                    continue
                
                limite_duro = LIMITES_DUROS_ALIMENTOS.get(ali_nombre, 999)
                limite_maximo = limite_duro * FACTOR_MAXIMO
                
                if gramos > limite_maximo:
                    plan[comida_nombre]['alimentos'][ali_nombre] = limite_maximo
            
            # Recalcular kcal_real después del enforce
            kcal_objetivo = plan[comida_nombre].get('kcal_objetivo', 1)
            kcal_real = sum(
                g * ALIMENTOS_BASE[n]['kcal'] / 100 
                for n, g in plan[comida_nombre]['alimentos'].items() 
                if n in ALIMENTOS_BASE
            )
            plan[comida_nombre]['kcal_real'] = kcal_real
            plan[comida_nombre]['desviacion_pct'] = abs(kcal_real - kcal_objetivo) / max(kcal_objetivo, 1) * 100
        
        # ============================================================
        # VALIDACIÓN FINAL: Verificar contrato de TODO el plan
        # ============================================================
        es_valido, errores_contrato = MealStructureContract.validar_plan_completo(plan)
        
        if not es_valido:
            comidas_ok = sum(1 for c in ['desayuno','almuerzo','comida','cena'] 
                            if c in plan and 'kcal_objetivo' in plan.get(c, {}))
            print(f"\n!ALERTA Plan cumple {comidas_ok}/4 comidas con contrato")
            for error in errores_contrato[:5]:  # Mostrar primeros 5 errores
                print(f"   {error}")
            
            # ============================================================
            # REAJUSTE AUTOMÁTICO: Intentar corregir antes de fallar
            # ============================================================
            print("\n[REAJUSTE AUTOMATICO] Iniciando ciclo de corrección...")
            plan, plan_corregido, logs_reajuste = ReajustadorPlan.reajustar_plan(plan)
            
            # Mostrar logs del reajuste
            for log in logs_reajuste:
                print(f"   {log}")
            
            if plan_corregido:
                print("\n[OK] Plan CORREGIDO después de reajuste automático")
                es_valido = True
            else:
                # Revalidar para obtener errores actualizados
                es_valido, errores_contrato = MealStructureContract.validar_plan_completo(plan)
                
                # ABORT en MODO_ESTRICTO solo si reajuste falló
                if MODO_ESTRICTO and not es_valido:
                    print("\n❌ PLAN INVALIDO - REAJUSTE AUTOMATICO FALLIDO (MODO_ESTRICTO)\n")
                    for e in errores_contrato:
                        print(f"   {e}")
                    raise Exception("Plan invalido por violacion de contrato energetico (>5%) - Reajuste fallido")
        else:
            print(f"\n[OK] Plan cumple contrato arquitectonico completamente")
        
        return plan


class GeneradorSalida:
    """#17: Genera salida (JSON principal, opciones PDF/web)."""
    
    @staticmethod
    def a_dict(cliente: ClienteEvaluacion, plan: dict) -> dict:
        """
        Convierte plan a diccionario estructurado.
        
        CONTRATO DE ENTRADA (Capa 3):
        - plan['desayuno|almuerzo|comida|cena'] = {
            'kcal_objetivo': float (OBLIGATORIO),
            'macros_objetivo': dict,
            'alimentos': dict,
            'kcal_real': float,
            'desviacion_pct': float
          }
        - plan['metadata_mes_anterior'] = dict (opcional)
        
        Esta función es defensiva y verifica el contrato.
        """
        resultado = {
            'cliente': {
                'id': cliente.id_cliente,
                'nombre': cliente.nombre,
                'edad': cliente.edad,
                'peso_kg': cliente.peso_kg,
                'estatura_cm': cliente.estatura_cm,
                'grasa_corporal_pct': cliente.grasa_corporal_pct,
            },
            'motor': {
                'masa_magra_kg': round(cliente.masa_magra, 2) if cliente.masa_magra else None,
                'tmb_kcal': round(cliente.tmb, 2) if cliente.tmb else None,
                'get_kcal': round(cliente.get_total, 2) if cliente.get_total else None,
                'actividad': cliente.nivel_actividad,
                'objetivo': cliente.objetivo,
            },
            'macros_diarios': {
                'kcal_objetivo': round(cliente.kcal_objetivo, 2) if cliente.kcal_objetivo else None,
                'proteina_g': round(cliente.proteina_g, 1) if cliente.proteina_g else None,
                'grasa_g': round(cliente.grasa_g, 1) if cliente.grasa_g else None,
                'carbs_g': round(cliente.carbs_g, 1) if cliente.carbs_g else None,
            },
            'plan': {},
        }
        
        # Validar y agregar comidas al plan (SOLO comidas válidas)
        comidas_requeridas = {'desayuno', 'almuerzo', 'comida', 'cena'}
        comidas_procesadas = set()
        
        for nombre_comida, comida in plan.items():
            # CRÍTICO:  Saltar metadatos (no es comida)
            if nombre_comida == 'metadata_mes_anterior':
                continue
            
            # Verificar que sea dict
            if not isinstance(comida, dict):
                print(f"⚠️ GeneradorSalida.a_dict(): {nombre_comida} no es dict, es {type(comida)}")
                continue
            
            # CRÍTICO: Verificar que exista kcal_objetivo (contrato de capa 3)
            if 'kcal_objetivo' not in comida:
                print(f"❌ GeneradorSalida.a_dict() CRÍTICO: {nombre_comida} FALTA 'kcal_objetivo'")
                continue
            
            # Verificar que sea número válido
            try:
                kcal_obj = float(comida['kcal_objetivo'])
                if kcal_obj <= 0:
                    print(f"✗ GeneradorSalida.a_dict(): {nombre_comida}['kcal_objetivo']={kcal_obj} inválido")
                    continue
            except (TypeError, ValueError):
                print(f"✗ GeneradorSalida.a_dict(): {nombre_comida}['kcal_objetivo'] no es número")
                continue
            
            # Validar otros campos requeridos
            campos_requeridos = {'kcal_real', 'desviacion_pct', 'macros_objetivo', 'alimentos'}
            campos_faltantes = campos_requeridos - set(comida.keys())
            if campos_faltantes:
                print(f"⚠️ {nombre_comida} falta campos: {campos_faltantes}")
                # Continuar de todas formas con valores default
            
            # Construir resultado con validación defensiva
            resultado['plan'][nombre_comida] = {
                'kcal_objetivo': round(comida.get('kcal_objetivo', 0), 1),
                'kcal_real': round(comida.get('kcal_real', 0), 1),
                'desviacion_pct': round(comida.get('desviacion_pct', 0), 2),
                'macros_objetivo': {
                    'proteina_g': round(comida.get('macros_objetivo', {}).get('proteina', 0), 1),
                    'carbs_g': round(comida.get('macros_objetivo', {}).get('carbs', 0), 1),
                    'grasa_g': round(comida.get('macros_objetivo', {}).get('grasa', 0), 1),
                },
                'alimentos': {
                    nombre: int(round(gramos / 10) * 10)
                    for nombre, gramos in comida.get('alimentos', {}).items()
                    if int(round(gramos / 10) * 10) > 10
                },
            }
            
            comidas_procesadas.add(nombre_comida)
        
        # Advertencia si faltan comidas
        comidas_faltantes = comidas_requeridas - comidas_procesadas
        if comidas_faltantes:
            print(f"⚠️ GeneradorSalida.a_dict(): Faltan comidas en resultado: {comidas_faltantes}")
        
        # Agregar metadatos de mes anterior si existen (sin error si no está)
        if 'metadata_mes_anterior' in plan:
            resultado['metadata_mes_anterior'] = plan['metadata_mes_anterior']
        
        return resultado
    
    @staticmethod
    def a_json(resultado_dict: dict) -> str:
        """Convierte a JSON."""
        import json
        return json.dumps(resultado_dict, indent=2, ensure_ascii=False)
    
    @staticmethod
    def guardar_json(resultado_dict: dict, nombre_archivo: str = None) -> str:
        """
        Guarda JSON a archivo.
        
        Formato de nombre: plan_${cliente_id}_${timestamp}.json
        Esto permite cargar fácilmente el último plan de un cliente.
        """
        import json
        from datetime import datetime
        
        if nombre_archivo is None:
            cliente_id = resultado_dict['cliente']['id']
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre_archivo = f"plan_{cliente_id}_{timestamp}.json"
        
        with open(nombre_archivo, 'w', encoding='utf-8') as f:
            json.dump(resultado_dict, f, indent=2, ensure_ascii=False)
        
        return nombre_archivo


# ============================================================================
# Validador cliente (separado de GeneradorSalida para evitar referencia indefinida)
# ============================================================================
class ValidadorCliente:
    """Valida datos según reglas de negocio del gym."""
    
    @staticmethod
    def validar_cliente(cliente: ClienteEvaluacion) -> tuple[bool, list[str]]:
        """
        Valida todos los datos del cliente.
        
        Args:
            cliente: Instancia de ClienteEvaluacion a validar
            
        Returns:
            Tupla (es_válido, lista_de_errores)
        """
        errores = []
        
        # Validar nombre
        if not cliente.nombre or not isinstance(cliente.nombre, str) or len(cliente.nombre.strip()) == 0:
            errores.append("ERROR: Nombre: Requerido y debe ser texto válido")
        
        # Validar edad
        if not isinstance(cliente.edad, (int, float)) or cliente.edad < 14 or cliente.edad > 80:
            errores.append(f"ERROR: Edad: Debe estar entre 14 y 80 años (actual: {cliente.edad})")
        
        # Validar peso
        if not isinstance(cliente.peso_kg, (int, float)) or cliente.peso_kg <= 30:
            errores.append(f"ERROR: Peso: Debe ser mayor a 30 kg (actual: {cliente.peso_kg})")
        
        # Validar estatura
        if not isinstance(cliente.estatura_cm, (int, float)) or cliente.estatura_cm < 100 or cliente.estatura_cm > 230:
            errores.append(f"ERROR: Estatura: Debe estar entre 100 y 230 cm (actual: {cliente.estatura_cm})")
        
        # Validar % grasa corporal
        if not isinstance(cliente.grasa_corporal_pct, (int, float)) or cliente.grasa_corporal_pct < 3 or cliente.grasa_corporal_pct > 60:
            errores.append(f"ERROR: Grasa Corporal: Debe estar entre 3% y 60% (actual: {cliente.grasa_corporal_pct}%)")
        
        # Validar nivel de actividad
        if cliente.nivel_actividad.lower() not in NIVELES_ACTIVIDAD:
            errores.append(f"ERROR: Nivel Actividad: Debe ser uno de {NIVELES_ACTIVIDAD} (actual: {cliente.nivel_actividad})")
        
        # Validar objetivo
        if cliente.objetivo.lower() not in OBJETIVOS_VALIDOS:
            errores.append(f"ERROR: Objetivo: Debe ser uno de {OBJETIVOS_VALIDOS} (actual: {cliente.objetivo})")
        
        es_valido = len(errores) == 0
        return es_valido, errores



# ============================================================================
# #4 NORMALIZACIÓN DE DATOS
# ============================================================================

class NormalizadorCliente:
    """Normaliza datos del cliente."""
    
    @staticmethod
    def normalizar(cliente: ClienteEvaluacion) -> ClienteEvaluacion:
        """
        Normaliza todos los datos del cliente.
        
        Args:
            cliente: Instancia a normalizar
            
        Returns:
            Cliente normalizado
        """
        # Convertir a float si es necesario
        try:
            cliente.peso_kg = float(cliente.peso_kg)
            cliente.estatura_cm = float(cliente.estatura_cm)
            cliente.grasa_corporal_pct = float(cliente.grasa_corporal_pct)
            cliente.edad = int(cliente.edad)
        except (ValueError, TypeError) as e:
            cliente.errores.append(f"ERROR: Conversión: Error al convertir a números: {str(e)}")
            return cliente
        
        # Normalizar strings (minúsculas y strip)
        cliente.nombre = cliente.nombre.strip() if isinstance(cliente.nombre, str) else ""
        cliente.nivel_actividad = cliente.nivel_actividad.lower().strip()
        cliente.objetivo = cliente.objetivo.lower().strip()
        
        # Establecer factor de actividad desde diccionario
        cliente.factor_actividad = FACTORES_ACTIVIDAD.get(cliente.nivel_actividad, 1.2)
        
        return cliente


# ============================================================================
# #2 CAPTURA DE DATOS: Input interactivo
# ============================================================================

class CapturadorDatos:
    """Captura datos del usuario de forma interactiva."""
    
    @staticmethod
    def solicitar_nombre() -> str:
        """Solicita nombre del cliente."""
        while True:
            nombre = input("Ingresa nombre del cliente: ").strip()
            if nombre and len(nombre) > 0:
                return nombre
            print("  WARN:  El nombre no puede estar vaco. Intenta de nuevo.")
    
    @staticmethod
    def solicitar_edad() -> int:
        """Solicita edad con validación básica."""
        while True:
            try:
                edad = int(input("Ingresa edad (14-80): "))
                if 14 <= edad <= 80:
                    return edad
                print(f"  WARN:  La edad debe estar entre 14 y 80. Intenta de nuevo.")
            except ValueError:
                print("  WARN:  Ingresa un nmero vlido para la edad.")
    
    @staticmethod
    def solicitar_peso() -> float:
        """Solicita peso en kg."""
        while True:
            try:
                peso = float(input("Ingresa peso (kg) [>30]: "))
                if peso > 30:
                    return peso
                print(f"  WARN:  El peso debe ser mayor a 30 kg. Intenta de nuevo.")
            except ValueError:
                print("  WARN:  Ingresa un nmero vlido para el peso.")
    
    @staticmethod
    def solicitar_estatura() -> float:
        """Solicita estatura en cm."""
        while True:
            try:
                estatura = float(input("Ingresa estatura (cm) [100-230]: "))
                if 100 <= estatura <= 230:
                    return estatura
                print(f"  WARN:  La estatura debe estar entre 100 y 230 cm. Intenta de nuevo.")
            except ValueError:
                print("  WARN:  Ingresa un nmero vlido para la estatura.")
    
    @staticmethod
    def solicitar_grasa_corporal() -> float:
        """Solicita porcentaje de grasa corporal."""
        while True:
            try:
                grasa = float(input("Ingresa % de grasa corporal [3-60]: "))
                if 3 <= grasa <= 60:
                    return grasa
                print(f"  WARN:  El % de grasa debe estar entre 3% y 60%. Intenta de nuevo.")
            except ValueError:
                print("  WARN:  Ingresa un nmero vlido para % grasa corporal.")
    
    @staticmethod
    def solicitar_nivel_actividad() -> str:
        """Solicita nivel de actividad con opciones."""
        opciones = list(NIVELES_ACTIVIDAD)
        print(f"  Opciones de actividad: {', '.join(opciones)}")
        while True:
            actividad = input(f"Ingresa nivel de actividad ({'/'.join(opciones)}): ").lower().strip()
            if actividad in opciones:
                return actividad
            print(f"  WARN:  Selecciona una opcin vlida.")
    
    @staticmethod
    def solicitar_objetivo() -> str:
        """Solicita objetivo con opciones."""
        opciones = list(OBJETIVOS_VALIDOS)
        print(f"  Opciones de objetivo: {', '.join(opciones)}")
        while True:
            objetivo = input(f"Ingresa objetivo ({'/'.join(opciones)}): ").lower().strip()
            if objetivo in opciones:
                return objetivo
            print(f"  WARN:  Selecciona una opcin vlida.")


# ============================================================================
# #3 INTEGRACIÓN CON BD (DETERMINISMO PURO - Sin estado persistente)
# ============================================================================


class ProcesadorEvaluacion:
    """Orquesta todo el flujo de evaluación del cliente."""
    
    def __init__(self):
        self.validador = ValidadorCliente()
        self.normalizador = NormalizadorCliente()
        self.capturador = CapturadorDatos()
        self.bd = GestorClientesBD()  # 🆕
    
    def crear_cliente_interactivo(self) -> ClienteEvaluacion:
        """
        Ejecuta el flujo completo: 1→2→3→4→5
        
        1. Cliente ingresa datos
        2. Staff captura los datos
        3. Sistema genera plan
        4. PDF se guarda
        5. Registro en BD
        """
        print("\n" + "="*70)
        print("[GYMS] MVP GYMS - EVALUACIÓN DE NUEVO CLIENTE")
        print("="*70)
        
        # 🆕 PRIMER PASO: Solicitar nombre ANTES de crear ID
        print("\n[BÚSQUEDA] Verificando cliente en BD...")
        nombre = self.capturador.solicitar_nombre()
        
        # 🆕 BUSCAR EN BD por nombre
        cliente_existe = self.bd.buscar_por_nombre(nombre)
        
        if cliente_existe:
            # ✅ CLIENTE YA EXISTE - Usar ID anterior
            print(f"      ℹ️ Cliente encontrado en BD!")
            cliente = ClienteEvaluacion()
            cliente.id_cliente = cliente_existe['id_cliente']
            cliente.nombre = nombre
            cliente.edad = cliente_existe['edad']
            cliente.peso_kg = cliente_existe['peso_kg']
            cliente.estatura_cm = cliente_existe['estatura_cm']
            cliente.grasa_corporal_pct = cliente_existe['grasa_corporal_pct']
            cliente.nivel_actividad = cliente_existe['nivel_actividad']
            cliente.objetivo = cliente_existe['objetivo']
            
            print(f"      ✅ ID: {cliente.id_cliente}")
            print(f"      📊 Planes anteriores: {self.bd.obtener_estadisticas(cliente.id_cliente)['total_planes']}")
        else:
            # ❌ CLIENTE NUEVO - Crear ID
            print(f"      ✨ Nuevo cliente")
            cliente = ClienteEvaluacion()
            cliente.nombre = nombre
            print(f"      ✅ ID asignado: {cliente.id_cliente}")
        
        # #2 CAPTURA: Solicitar datos
        print("\n[2/5] INPUT: Capturando datos básicos...")
        
        # Si es cliente nuevo, solicitar todos los datos
        if not cliente_existe:
            cliente.edad = self.capturador.solicitar_edad()
            cliente.peso_kg = self.capturador.solicitar_peso()
            cliente.estatura_cm = self.capturador.solicitar_estatura()
            cliente.grasa_corporal_pct = self.capturador.solicitar_grasa_corporal()
            cliente.nivel_actividad = self.capturador.solicitar_nivel_actividad()
            cliente.objetivo = self.capturador.solicitar_objetivo()
            print("      OK Datos capturados correctamente")
        else:
            # Si es cliente existente, preguntar si cambió algo
            print(f"      ℹ️ Datos anteriores:")
            print(f"         Edad: {cliente.edad} | Peso: {cliente.peso_kg}kg | Objetivo: {cliente.objetivo}")
            cambiar = input("\n      ¿Deseas cambiar algún dato? (s/n): ").lower().strip()
            
            if cambiar == 's':
                print("\n      Ingresa los nuevos datos (deja en blanco para mantener anterior):")
                edad_input = input("      Edad (14-80): ").strip()
                if edad_input:
                    cliente.edad = int(edad_input)
                
                peso_input = input("      Peso (kg) [>30]: ").strip()
                if peso_input:
                    cliente.peso_kg = float(peso_input)
                
                estatura_input = input("      Estatura (cm) [100-230]: ").strip()
                if estatura_input:
                    cliente.estatura_cm = float(estatura_input)
                
                grasa_input = input("      Grasa corporal % [3-60]: ").strip()
                if grasa_input:
                    cliente.grasa_corporal_pct = float(grasa_input)
                
                actividad_input = input("      Nivel de actividad (nula/leve/moderada/intensa): ").strip()
                if actividad_input:
                    cliente.nivel_actividad = actividad_input
                
                objetivo_input = input("      Objetivo (deficit/mantenimiento/superavit): ").strip()
                if objetivo_input:
                    cliente.objetivo = objetivo_input
                
                print("      ✅ Datos actualizados")
            else:
                print("      ✅ Manteniendo datos anteriores")
        
        # #3 VALIDACIÓN
        print("\n[3/5] VALIDAR: Verificando datos...")
        es_valido, errores = self.validador.validar_cliente(cliente)
        if not es_valido:
            print("      ERROR: Errores encontrados:")
            for error in errores:
                print(f"         {error}")
            return cliente
        
        print("      OK Todos los datos son válidos")
        cliente.validado = True
        
        # NORMALIZACIÓN
        cliente = self.normalizador.normalizar(cliente)
        
        # MOTOR
        print("\n[4/5] MOTOR: Calculando (Katch-McArdle)...")
        motor = MotorNutricional()
        cliente = motor.calcular_motor(cliente)
        print("      OK Motor ejecutado")
        
        # PLAN (Sistema 100% DETERMINISTA + ROTACIÓN por plan_numero)
        print("\n[5/5] PLAN: Generando (modo determinista con rotación)...")
        
        # 🔢 OBTENER NÚMERO DE PLAN DESDE BD (planes previos + 1)
        stats = self.bd.obtener_estadisticas(cliente.id_cliente)
        plan_numero = stats['total_planes'] + 1
        print(f"      Plan #{plan_numero} para este cliente")
        
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=plan_numero)
        
        # 🆕 GENERAR PDF
        print("\n📄 PDF: Generando...")
        
        # Crear carpeta del cliente dentro de CARPETA_PRINCIPAL
        nombre_limpio = limpiar_nombre(cliente.nombre)
        carpeta_cliente = os.path.join(CARPETA_PRINCIPAL, nombre_limpio)
        os.makedirs(carpeta_cliente, exist_ok=True)
        
        # Versionar por timestamp para múltiples planes del mismo cliente
        from datetime import datetime as dt
        timestamp = dt.now().strftime("%Y%m%d_%H%M%S")
        nombre_pdf = f"plan_{timestamp}.pdf"
        ruta_pdf_completa = os.path.join(carpeta_cliente, nombre_pdf)
        
        generador_pdf = GeneradorPDFProfesional(ruta_pdf_completa)
        ruta_pdf = generador_pdf.generar(cliente, plan)
        print(f"      OK {ruta_pdf}")
        
        # Abrir PDF automáticamente
        if ruta_pdf:
            try:
                os.startfile(ruta_pdf)
                print("      PDF abierto automaticamente")
            except Exception as e:
                print(f"      No se pudo abrir el PDF: {e}")
        
        # 🆕 GENERAR JSON
        print("\n📊 JSON: Generando...")
        nombre_json = f"plan_{cliente.id_cliente}_{timestamp}.json"
        
        generador = GeneradorSalida()
        resultado_dict = generador.a_dict(cliente, plan)
        ruta_json = generador.guardar_json(resultado_dict, f"datos/{nombre_json}")
        print(f"      OK {ruta_json}")
        
        # 🆕 GUARDAR EN BD
        print("\n💾 BD: Registrando...")
        if not cliente_existe:
            self.bd.crear_cliente({
                'id_cliente': cliente.id_cliente,
                'nombre': cliente.nombre,
                'fecha_creacion': cliente.fecha_creacion,
                'edad': cliente.edad,
                'peso_kg': cliente.peso_kg,
                'estatura_cm': cliente.estatura_cm,
                'grasa_corporal_pct': cliente.grasa_corporal_pct,
                'nivel_actividad': cliente.nivel_actividad,
                'objetivo': cliente.objetivo,
                'kcal_objetivo': cliente.kcal_objetivo
            })
            print("      OK Cliente creado en BD")
        
        # Registrar plan (solo comidas válidas, excluir metadata)
        comidas_validas = ['desayuno', 'almuerzo', 'comida', 'cena']
        kcal_real = sum(plan[c].get('kcal_real', 0) for c in comidas_validas if c in plan)
        desv = abs(kcal_real - cliente.kcal_objetivo) / cliente.kcal_objetivo * 100
        self.bd.registrar_plan(cliente.id_cliente, ruta_pdf, ruta_json, kcal_real, desv)
        print("      OK Plan registrado en BD (sin estado persistente de rotación)")
        print("      OK Historial actualizado")
        
        # RESUMEN FINAL
        print("\n" + "="*70)
        print("✅ FLUJO COMPLETADO")
        print("="*70)
        print(f"Cliente: {cliente.nombre} (ID: {cliente.id_cliente})")
        print(f"Plan: #{plan_numero} | Rotación | Kcal: {kcal_real:.0f} | Desv: {desv:.1f}%")
        print(f"PDF: {ruta_pdf}")
        print(f"JSON: {ruta_json}")
        print("="*70 + "\n")
        
        return cliente


# ============================================================================
# SCRIPT PRINCIPAL
# ============================================================================

def ejecutar_demo_gym():
    """
    Demo completa del sistema de generación de planes nutricionales.
    
    Crea 3 clientes con diferentes objetivos y genera sus planes:
    - Cliente Déficit: 80kg, 20% grasa, actividad moderada
    - Cliente Mantenimiento: 70kg, 18% grasa, actividad leve
    - Cliente Superávit: 75kg, 15% grasa, actividad intensa
    """
    import os
    
    # Crear directorios si no existen
    os.makedirs("planes", exist_ok=True)
    os.makedirs("datos", exist_ok=True)
    
    # Definir los 3 clientes de prueba
    clientes_config = [
        {
            'nombre': 'Cliente Deficit',
            'id_cliente': 'DEMO_DEF',
            'edad': 30,
            'peso_kg': 80.0,
            'estatura_cm': 175,
            'grasa_corporal_pct': 20.0,
            'nivel_actividad': 'moderada',
            'objetivo': 'deficit',
        },
        {
            'nombre': 'Cliente Mantenimiento',
            'id_cliente': 'DEMO_MAN',
            'edad': 28,
            'peso_kg': 70.0,
            'estatura_cm': 170,
            'grasa_corporal_pct': 18.0,
            'nivel_actividad': 'leve',
            'objetivo': 'mantenimiento',
        },
        {
            'nombre': 'Cliente Superavit',
            'id_cliente': 'DEMO_SUP',
            'edad': 25,
            'peso_kg': 75.0,
            'estatura_cm': 180,
            'grasa_corporal_pct': 15.0,
            'nivel_actividad': 'intensa',
            'objetivo': 'superavit',
        },
    ]
    
    resultados = []
    
    for config in clientes_config:
        print("\n" + "="*70)
        print(f"PROCESANDO: {config['nombre'].upper()}")
        print("="*70)
        
        # 1. Crear instancia de ClienteEvaluacion
        cliente = ClienteEvaluacion(
            nombre=config['nombre'],
            id_cliente=config['id_cliente'],
            edad=config['edad'],
            peso_kg=config['peso_kg'],
            estatura_cm=config['estatura_cm'],
            grasa_corporal_pct=config['grasa_corporal_pct'],
            nivel_actividad=config['nivel_actividad'],
            objetivo=config['objetivo'],
        )
        
        # Asignar factor de actividad
        cliente.factor_actividad = FACTORES_ACTIVIDAD.get(cliente.nivel_actividad, 1.2)
        print(f"  [1] Cliente creado: {cliente.id_cliente}")
        print(f"      Peso: {cliente.peso_kg}kg | Grasa: {cliente.grasa_corporal_pct}% | Actividad: {cliente.nivel_actividad}")
        
        # 2. MotorNutricional.calcular_motor
        print("  [2] Ejecutando MotorNutricional.calcular_motor...")
        cliente = MotorNutricional.calcular_motor(cliente)
        print(f"      TMB: {cliente.tmb:.0f} | GET: {cliente.get_total:.0f} | Kcal objetivo: {cliente.kcal_objetivo:.0f}")
        
        # 3. AjusteCaloricoMensual.aplicar_ajuste
        print("  [3] Ejecutando AjusteCaloricoMensual.aplicar_ajuste...")
        kcal_ajustado, ajuste_aplicado = AjusteCaloricoMensual.aplicar_ajuste(
            cliente_id=cliente.id_cliente,
            peso_actual=cliente.peso_kg,
            objetivo=cliente.objetivo,
            kcal_objetivo_base=cliente.kcal_objetivo,
            plan_anterior=None,  # Demo sin plan anterior
            directorio_planes="planes"
        )
        print(f"      Kcal ajustado: {kcal_ajustado:.0f} | Ajuste aplicado: {ajuste_aplicado}")
        
        # 4. DistribuidorComidas.distribuir
        print("  [4] Ejecutando DistribuidorComidas.distribuir...")
        distribucion = DistribuidorComidas.distribuir(
            cliente.kcal_objetivo,
            cliente.proteina_g,
            cliente.grasa_g,
            cliente.carbs_g
        )
        print(f"      Desayuno: {distribucion['desayuno']['kcal']:.0f} kcal")
        print(f"      Almuerzo: {distribucion['almuerzo']['kcal']:.0f} kcal")
        print(f"      Comida: {distribucion['comida']['kcal']:.0f} kcal")
        print(f"      Cena: {distribucion['cena']['kcal']:.0f} kcal")
        
        # 5. ConstructorPlanNuevo.construir
        print("  [5] Ejecutando ConstructorPlanNuevo.construir...")
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1, directorio_planes="planes")
        
        # 6. MealStructureContract.validar_plan_completo
        print("  [6] Ejecutando MealStructureContract.validar_plan_completo...")
        es_valido, errores = MealStructureContract.validar_plan_completo(plan)
        if es_valido:
            print("      Plan VÁLIDO según contrato")
        else:
            print(f"      Plan INVÁLIDO: {errores}")
            
            # ABORT en MODO_ESTRICTO antes de generar PDF
            if MODO_ESTRICTO:
                print("\n❌ PLAN INVALIDO - EJECUCION DETENIDA (MODO_ESTRICTO)\n")
                for e in errores:
                    print(f"   {e}")
                raise Exception("Plan invalido por violacion de contrato energetico (>5%)")
        
        # 7. GeneradorPDFProfesional.generar
        print("  [7] Ejecutando GeneradorPDFProfesional.generar...")
        
        # Crear carpeta del cliente dentro de CARPETA_PRINCIPAL
        nombre_limpio = limpiar_nombre(cliente.nombre)
        carpeta_cliente = os.path.join(CARPETA_PRINCIPAL, nombre_limpio)
        os.makedirs(carpeta_cliente, exist_ok=True)
        
        from datetime import datetime as dt
        timestamp = dt.now().strftime("%Y%m%d_%H%M%S")
        nombre_pdf = f"demo_{timestamp}.pdf"
        ruta_pdf_completa = os.path.join(carpeta_cliente, nombre_pdf)
        
        generador_pdf = GeneradorPDFProfesional(ruta_pdf_completa)
        ruta_pdf = generador_pdf.generar(cliente, plan)
        print(f"      PDF generado: {ruta_pdf}")
        
        # Calcular desviación máxima
        comidas_validas = ['desayuno', 'almuerzo', 'comida', 'cena']
        desviacion_max = max(
            plan[c].get('desviacion_pct', 0) for c in comidas_validas if c in plan
        )
        kcal_real = sum(plan[c].get('kcal_real', 0) for c in comidas_validas if c in plan)
        
        # Guardar resultado
        resultados.append({
            'id_cliente': cliente.id_cliente,
            'kcal_objetivo': cliente.kcal_objetivo,
            'kcal_real': kcal_real,
            'desviacion_max': desviacion_max,
            'pdf': ruta_pdf,
            'valido': es_valido,
        })
        
        # Imprimir resumen del cliente
        print("\n  " + "-"*60)
        print(f"  ID cliente: {cliente.id_cliente}")
        print(f"  kcal objetivo final: {cliente.kcal_objetivo:.0f}")
        print(f"  desviación máxima encontrada: {desviacion_max:.2f}%")
        print("  PLAN GENERADO CORRECTAMENTE")
        print("  " + "-"*60)
    
    # Resumen final de todos los clientes
    print("\n" + "="*70)
    print("RESUMEN DEMO COMPLETA")
    print("="*70)
    for r in resultados:
        estado = "OK" if r['valido'] else "ERROR"
        print(f"  [{estado}] {r['id_cliente']}: {r['kcal_objetivo']:.0f} kcal | Desv max: {r['desviacion_max']:.2f}% | {r['pdf']}")
    print("="*70 + "\n")
    
    return resultados


# ============================================================================
# INTERFAZ GRAFICA - CustomTkinter
# ============================================================================

class GymApp(ctk.CTk):
    """Aplicacion principal con CustomTkinter en modo oscuro."""
    
    # Colores del tema gym sobrio
    COLOR_FONDO = "#1C1C1C"
    COLOR_ROJO_OSCURO = "#8B0000"
    COLOR_ROJO_HOVER = "#A00000"
    COLOR_AMARILLO_MOSTAZA = "#D4AF37"
    COLOR_AMARILLO_HOVER = "#C9A227"
    COLOR_TEXTO = "#FFFFFF"
    COLOR_TEXTO_SECUNDARIO = "#B0B0B0"
    COLOR_FRAME = "#2A2A2A"
    COLOR_ENTRY = "#333333"
    COLOR_BORDE = "#8B0000"
    
    def __init__(self):
        super().__init__()

        # Configuracion de la ventana principal
        self.title("Metodo Base - Generador de Planes Nutricionales")
        self.geometry("750x800")
        self.resizable(False, False)
        self.configure(fg_color=self.COLOR_FONDO)

        # Configurar apariencia
        ctk.set_appearance_mode("Dark")
        
        # Crear canvas para fondo con watermark
        self.canvas_fondo = Canvas(self, bg=self.COLOR_FONDO, highlightthickness=0)
        self.canvas_fondo.place(relx=0, rely=0, relwidth=1, relheight=1)
        
        # Cargar y mostrar watermark del logo
        self._crear_watermark()
        
        # Frame principal sobre el canvas
        self.frame_principal = ctk.CTkFrame(self, fg_color="transparent")
        self.frame_principal.place(relx=0, rely=0, relwidth=1, relheight=1)

        # Titulo Principal - "Metodo Base"
        try:
            fuente_titulo = ctk.CTkFont(family="Montserrat", size=32, weight="bold")
            fuente_subtitulo = ctk.CTkFont(family="Montserrat", size=14)
        except:
            fuente_titulo = ctk.CTkFont(family="Segoe UI", size=32, weight="bold")
            fuente_subtitulo = ctk.CTkFont(family="Segoe UI", size=14)
        
        self.lbl_titulo = ctk.CTkLabel(
            self.frame_principal, 
            text="Metodo Base", 
            font=fuente_titulo,
            text_color=self.COLOR_TEXTO
        )
        self.lbl_titulo.pack(pady=(30, 5))
        
        self.lbl_subtitulo = ctk.CTkLabel(
            self.frame_principal, 
            text="By Consultoria Hernandez", 
            font=fuente_subtitulo,
            text_color=self.COLOR_TEXTO_SECUNDARIO
        )
        self.lbl_subtitulo.pack(pady=(0, 25))

        # Frame contenedor del formulario
        self.frame_form = ctk.CTkFrame(
            self.frame_principal, 
            fg_color=self.COLOR_FRAME,
            border_color=self.COLOR_BORDE,
            border_width=1,
            corner_radius=15
        )
        self.frame_form.pack(pady=10, padx=40, fill="both", expand=True)

        # --- CAMPOS DEL FORMULARIO ---
        
        # 1. Nombre
        self._crear_campo("NOMBRE COMPLETO:", 0)
        self.entry_nombre = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: Oscar Hernandez", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_nombre.grid(row=0, column=1, padx=15, pady=12, sticky="ew")

        # 2. Telefono
        self._crear_campo("TELEFONO:", 1)
        self.entry_telefono = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: 5213312345678", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_telefono.grid(row=1, column=1, padx=15, pady=12, sticky="ew")

        # 3. Edad
        self._crear_campo("EDAD:", 2)
        self.entry_edad = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: 25", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_edad.grid(row=2, column=1, padx=15, pady=12, sticky="ew")

        # 4. Peso
        self._crear_campo("PESO (kg):", 3)
        self.entry_peso = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: 80.5", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_peso.grid(row=3, column=1, padx=15, pady=12, sticky="ew")

        # 5. Estatura
        self._crear_campo("ESTATURA (cm):", 4)
        self.entry_estatura = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: 175", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_estatura.grid(row=4, column=1, padx=15, pady=12, sticky="ew")

        # 6. Grasa Corporal
        self._crear_campo("GRASA CORPORAL (%):", 5)
        self.entry_grasa = ctk.CTkEntry(
            self.frame_form, 
            placeholder_text="Ej: 18", 
            width=300,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            corner_radius=8
        )
        self.entry_grasa.grid(row=5, column=1, padx=15, pady=12, sticky="ew")

        # 7. Nivel de Actividad (readonly)
        self._crear_campo("NIVEL DE ACTIVIDAD:", 6)
        self.combo_actividad = ctk.CTkComboBox(
            self.frame_form, 
            values=list(NIVELES_ACTIVIDAD), 
            width=300,
            state="readonly",
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            button_color=self.COLOR_ROJO_OSCURO,
            button_hover_color=self.COLOR_ROJO_HOVER,
            dropdown_fg_color=self.COLOR_FRAME,
            corner_radius=8
        )
        self.combo_actividad.grid(row=6, column=1, padx=15, pady=12, sticky="ew")
        self.combo_actividad.set("moderada")

        # 8. Objetivo (readonly)
        self._crear_campo("OBJETIVO:", 7)
        self.combo_objetivo = ctk.CTkComboBox(
            self.frame_form, 
            values=list(OBJETIVOS_VALIDOS), 
            width=300,
            state="readonly",
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            button_color=self.COLOR_ROJO_OSCURO,
            button_hover_color=self.COLOR_ROJO_HOVER,
            dropdown_fg_color=self.COLOR_FRAME,
            corner_radius=8
        )
        self.combo_objetivo.grid(row=7, column=1, padx=15, pady=12, sticky="ew")
        self.combo_objetivo.set("mantenimiento")

        # Configurar columnas del grid
        self.frame_form.grid_columnconfigure(1, weight=1)

        # --- BOTONES ---
        
        # Boton principal - ROJO OSCURO
        self.btn_procesar = ctk.CTkButton(
            self.frame_principal, 
            text="GENERAR PLAN & PDF", 
            command=self._on_procesar_click, 
            height=55, 
            font=ctk.CTkFont(size=18, weight="bold"),
            fg_color=self.COLOR_ROJO_OSCURO,
            hover_color=self.COLOR_ROJO_HOVER,
            border_color=self.COLOR_ROJO_OSCURO,
            border_width=2,
            corner_radius=12
        )
        self.btn_procesar.pack(pady=(25, 12), padx=50, fill="x")
        
        # Boton WhatsApp - AMARILLO MOSTAZA
        self.btn_whatsapp = ctk.CTkButton(
            self.frame_principal,
            text="ENVIAR POR WHATSAPP",
            command=self.enviar_por_whatsapp,
            state="disabled",
            height=45,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=self.COLOR_AMARILLO_MOSTAZA,
            hover_color=self.COLOR_AMARILLO_HOVER,
            text_color="#1C1C1C",
            border_color=self.COLOR_AMARILLO_MOSTAZA,
            border_width=2,
            corner_radius=10
        )
        self.btn_whatsapp.pack(pady=(0, 20), padx=70, fill="x")

        # Log de operaciones
        self.lbl_status = ctk.CTkLabel(
            self.frame_principal, 
            text="Registro de Operaciones:", 
            anchor="w", 
            font=ctk.CTkFont(weight="bold"),
            text_color=self.COLOR_TEXTO
        )
        self.lbl_status.pack(padx=40, pady=(10, 0), fill="x")

        self.textbox_log = ctk.CTkTextbox(
            self.frame_principal, 
            height=100,
            fg_color=self.COLOR_ENTRY,
            border_color=self.COLOR_BORDE,
            border_width=1,
            corner_radius=8
        )
        self.textbox_log.pack(padx=40, pady=(5, 10), fill="x")
        
        # Boton abrir PDF
        self.btn_abrir_pdf = ctk.CTkButton(
            self.frame_principal, 
            text="Abrir Ultimo PDF", 
            state="disabled", 
            command=self._abrir_pdf,
            fg_color=self.COLOR_FRAME,
            hover_color="#3A3A3A",
            border_color=self.COLOR_BORDE,
            border_width=1,
            corner_radius=8
        )
        self.btn_abrir_pdf.pack(pady=(0, 20))
        
        self.ultimo_pdf = None
        self.ultima_ruta_pdf = None
        self._log("Sistema listo. Esperando datos...")

    def _crear_watermark(self):
        """Crea el fondo con logo difuminado como marca de agua."""
        try:
            if os.path.exists(RUTA_LOGO):
                # Cargar imagen
                logo_img = Image.open(RUTA_LOGO)
                
                # Redimensionar logo para que sea grande pero no excesivo
                logo_size = 350
                logo_img = logo_img.resize((logo_size, logo_size), Image.Resampling.LANCZOS)
                
                # Convertir a RGBA si no lo es
                if logo_img.mode != 'RGBA':
                    logo_img = logo_img.convert('RGBA')
                
                # Reducir opacidad significativamente (marca de agua tenue)
                alpha = logo_img.split()[3]
                alpha = ImageEnhance.Brightness(alpha).enhance(0.08)  # Muy tenue
                logo_img.putalpha(alpha)
                
                # Crear imagen de fondo del tamano de la ventana
                bg_width, bg_height = 750, 800
                bg_image = Image.new('RGBA', (bg_width, bg_height), self.COLOR_FONDO + 'FF')
                
                # Centrar logo
                x = (bg_width - logo_size) // 2
                y = (bg_height - logo_size) // 2
                bg_image.paste(logo_img, (x, y), logo_img)
                
                # Convertir a PhotoImage
                self.watermark_photo = ImageTk.PhotoImage(bg_image)
                self.canvas_fondo.create_image(0, 0, anchor="nw", image=self.watermark_photo)
        except Exception as e:
            # Si falla la carga del watermark, continuar sin el
            pass

    def _crear_campo(self, texto, fila):
        label = ctk.CTkLabel(
            self.frame_form, 
            text=texto, 
            anchor="w",
            font=ctk.CTkFont(weight="bold"),
            text_color=self.COLOR_TEXTO
        )
        label.grid(row=fila, column=0, padx=15, pady=12, sticky="w")

    def _log(self, mensaje):
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.textbox_log.insert("end", f"[{timestamp}] {mensaje}\n")
        self.textbox_log.see("end")

    def _on_procesar_click(self):
        """Callback del boton. Ejecuta en hilo separado."""
        self.btn_procesar.configure(state="disabled", text="Procesando...")
        thread = threading.Thread(target=self._procesar_datos)
        thread.start()

    def _procesar_datos(self):
        """Proceso de generacion del plan y PDF."""
        try:
            self._log("Iniciando procesamiento...")
            
            # 1. Obtener y Validar Datos
            nombre = self.entry_nombre.get().strip()
            if not nombre:
                raise ValueError("El nombre es obligatorio")
            
            telefono = self.entry_telefono.get().strip()
            if telefono:
                # Validar que solo contenga números
                if not telefono.isdigit():
                    raise ValueError("Telefono invalido: solo numeros, sin espacios ni simbolos")
                if len(telefono) < 10:
                    raise ValueError("Telefono invalido: debe tener al menos 10 digitos")
            
            edad = int(self.entry_edad.get())
            if edad < 1:
                raise ValueError("Edad invalida: debe ser mayor a 0 anos")
            
            peso = float(self.entry_peso.get())
            if peso < 20:
                raise ValueError("Peso invalido: el peso minimo permitido es 20 kg")
            if peso > 155:
                raise ValueError("Peso invalido: el peso maximo permitido es 155 kg")
            
            estatura = float(self.entry_estatura.get())
            
            grasa = float(self.entry_grasa.get())
            if grasa < 5:
                raise ValueError("Grasa corporal invalida: el porcentaje minimo permitido es 5%")
            
            actividad = self.combo_actividad.get()
            objetivo = self.combo_objetivo.get()

            # 2. Crear Objeto Cliente
            cliente = ClienteEvaluacion(
                nombre=nombre,
                telefono=telefono if telefono else None,
                edad=edad,
                peso_kg=peso,
                estatura_cm=estatura,
                grasa_corporal_pct=grasa,
                nivel_actividad=actividad,
                objetivo=objetivo
            )
            
            cliente.factor_actividad = FACTORES_ACTIVIDAD.get(actividad, 1.2)
            self._log(f"Cliente creado: {cliente.nombre} ({cliente.objetivo})")

            # 3. Ejecutar Motor Nutricional
            cliente = MotorNutricional.calcular_motor(cliente)
            self._log(f"TMB={cliente.tmb:.0f}, GET={cliente.get_total:.0f}, Kcal={cliente.kcal_objetivo:.0f}")

            # 4. Generar Plan
            dir_planes = os.path.join(os.path.dirname(os.path.abspath(__file__)), "planes")
            os.makedirs(dir_planes, exist_ok=True)
            
            plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1, directorio_planes=dir_planes)
            self._log("Plan nutricional estructurado correctamente.")

            # 5. Generar PDF
            nombre_limpio = limpiar_nombre(cliente.nombre)
            carpeta_cliente = os.path.join(CARPETA_PRINCIPAL, nombre_limpio)
            os.makedirs(carpeta_cliente, exist_ok=True)
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre_pdf = f"plan_{timestamp}.pdf"
            ruta_pdf = os.path.join(carpeta_cliente, nombre_pdf)
            
            generador = GeneradorPDFProfesional(ruta_salida=ruta_pdf)
            ruta_final = generador.generar(cliente, plan)
            
            if ruta_final:
                self._log(f"PDF generado: {nombre_pdf}")
                self._log(f"Ubicacion: {carpeta_cliente}")
                self.ultimo_pdf = ruta_final
                self.ultima_ruta_pdf = ruta_final
                self.after(0, lambda: self.btn_abrir_pdf.configure(state="normal"))
                self.after(0, lambda: self.btn_whatsapp.configure(state="normal"))
                # Abrir PDF automáticamente
                try:
                    os.startfile(ruta_final)
                    self._log("PDF abierto automaticamente")
                except Exception as e:
                    self._log(f"No se pudo abrir el PDF: {e}")
                messagebox.showinfo("Exito", f"Plan generado correctamente.\n\nArchivo: {nombre_pdf}")
            else:
                self._log("ERROR: No se pudo generar el PDF")
                messagebox.showerror("Error", "No se pudo generar el archivo PDF.")

        except ValueError as ve:
            self._log(f"Error de validacion: {ve}")
            messagebox.showerror("Error de Validacion", f"Por favor verifica los datos.\nDetalle: {ve}")
        except Exception as e:
            self._log(f"ERROR: {str(e)}")
            messagebox.showerror("Error", f"Ocurrio un error:\n{str(e)}")
            import traceback
            traceback.print_exc()
        finally:
            self.after(0, lambda: self.btn_procesar.configure(state="normal", text="GENERAR PLAN & PDF"))

    def _abrir_pdf(self):
        """Abre el ultimo PDF generado."""
        if self.ultimo_pdf and os.path.exists(self.ultimo_pdf):
            os.startfile(self.ultimo_pdf)
        else:
            messagebox.showwarning("Aviso", "No hay PDF disponible para abrir.")

    def enviar_por_whatsapp(self):
        """Abre WhatsApp Web con mensaje predefinido para el cliente."""
        if not self.ultima_ruta_pdf:
            messagebox.showerror("Error", "Primero debes generar el plan.")
            return

        telefono = self.entry_telefono.get().strip()

        if not telefono.isdigit():
            messagebox.showerror("Error", "Teléfono inválido.")
            return

        if not telefono.startswith("52"):
            messagebox.showerror("Error", "El número debe iniciar con 52 (México).")
            return

        nombre = self.entry_nombre.get().strip()

        mensaje = (
            f"Hola {nombre}, 👋\n\n"
            "Tu plan personalizado Método Base ya está listo.\n\n"
            "Adjunto encontrarás tu estructura nutricional profesional.\n\n"
            "Cualquier duda consulta directamente con tu entrenador.\n\n"
            "Método Base\n"
            "Consultoría Hernández"
        )

        mensaje_codificado = urllib.parse.quote(mensaje)
        url = f"https://wa.me/{telefono}?text={mensaje_codificado}"

        webbrowser.open(url)
        
        messagebox.showinfo(
            "WhatsApp",
            "WhatsApp Web abierto. Adjunta el PDF manualmente y envía."
        )


if __name__ == "__main__":
    if GUI_DISPONIBLE:
        # Lanzar interfaz grafica
        ctk.set_appearance_mode("Dark")
        ctk.set_default_color_theme("blue")
        app = GymApp()
        app.mainloop()
    else:
        # Fallback a modo consola si no hay CustomTkinter
        print("\n" + "="*60)
        print("    SISTEMA MVP GYMS - GENERADOR DE PLANES NUTRICIONALES")
        print("    (Modo Consola - instala customtkinter para GUI)")
        print("="*60)
        
        # Crear directorios si no existen
        os.makedirs("planes", exist_ok=True)
        os.makedirs("datos", exist_ok=True)
        
        print("\nIngrese los datos del cliente:\n")
        
        nombre = input("Nombre completo: ").strip()
        if not nombre:
            nombre = "Cliente"
        
        while True:
            try:
                edad = int(input("Edad (14-80): "))
                if 14 <= edad <= 80:
                    break
                print("  -> Edad debe estar entre 14 y 80 anos.")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        while True:
            try:
                peso = float(input("Peso (kg): "))
                if 30 <= peso <= 250:
                    break
                print("  -> Peso debe estar entre 30 y 250 kg.")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        while True:
            try:
                altura = float(input("Estatura (cm): "))
                if 100 <= altura <= 250:
                    break
                print("  -> Estatura debe estar entre 100 y 250 cm.")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        while True:
            try:
                grasa = float(input("Grasa corporal (%): "))
                if 3 <= grasa <= 60:
                    break
                print("  -> Grasa corporal debe estar entre 3% y 60%.")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        print("\nNivel de actividad fisica:")
        print("  1. Sedentario (nula)")
        print("  2. Leve")
        print("  3. Moderada")
        print("  4. Intensa")
        
        niveles = {1: "nula", 2: "leve", 3: "moderada", 4: "intensa"}
        while True:
            try:
                opcion = int(input("Seleccione (1-4): "))
                if opcion in niveles:
                    nivel = niveles[opcion]
                    break
                print("  -> Seleccione una opcion valida (1-4).")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        print("\nObjetivo nutricional:")
        print("  1. Deficit (bajar de peso)")
        print("  2. Mantenimiento")
        print("  3. Superavit (subir de peso/volumen)")
        
        objetivos = {1: "deficit", 2: "mantenimiento", 3: "superavit"}
        while True:
            try:
                opcion = int(input("Seleccione (1-3): "))
                if opcion in objetivos:
                    objetivo = objetivos[opcion]
                    break
                print("  -> Seleccione una opcion valida (1-3).")
            except ValueError:
                print("  -> Ingrese un numero valido.")
        
        print("\n" + "-"*40)
        print("Procesando...")
        
        # Crear cliente
        cliente = ClienteEvaluacion(
            nombre=nombre,
            edad=edad,
            peso_kg=peso,
            estatura_cm=altura,
            grasa_corporal_pct=grasa,
            nivel_actividad=nivel,
            objetivo=objetivo
        )
        
        cliente.factor_actividad = FACTORES_ACTIVIDAD.get(nivel, 1.2)
        cliente = MotorNutricional.calcular_motor(cliente)
        plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1, directorio_planes="planes")
        
        nombre_limpio = limpiar_nombre(cliente.nombre)
        carpeta_cliente = os.path.join(CARPETA_PRINCIPAL, nombre_limpio)
        os.makedirs(carpeta_cliente, exist_ok=True)
        
        nombre_pdf = f"plan_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
        ruta_pdf_completa = os.path.join(carpeta_cliente, nombre_pdf)
        generador = GeneradorPDFProfesional(ruta_pdf_completa)
        ruta_pdf = generador.generar(cliente, plan)
        
        comidas = ['desayuno', 'almuerzo', 'comida', 'cena']
        kcal_real = sum(plan[c].get('kcal_real', 0) for c in comidas if c in plan)
        desv_max = max(plan[c].get('desviacion_pct', 0) for c in comidas if c in plan)
        
        print("\n" + "="*60)
        print("  PLAN GENERADO EXITOSAMENTE!")
        print("="*60)
        print(f"\n  Cliente: {nombre}")
        print(f"  Objetivo: {objetivo.upper()}")
        print(f"  Kcal objetivo: {cliente.kcal_objetivo:.0f}")
        print(f"  Kcal reales: {kcal_real:.0f}")
        print(f"  Desviacion maxima: {desv_max:.2f}%")
        print(f"\n  PDF guardado en: {ruta_pdf}")
        print("\n" + "="*60)