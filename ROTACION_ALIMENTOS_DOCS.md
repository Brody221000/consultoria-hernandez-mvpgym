
# 🔄 SISTEMA DE ROTACIÓN DE ALIMENTOS - Documentación

## Resumen Ejecutivo

El sistema genera **planes diferentes para el mismo cliente** aunque los datos sean idénticos. Esto permite usar el sistema **cada 3 semanas para cambios de rotación y seguimiento**.

### Características Principales

✅ **Determinista**: Cada plan_numero genera siempre el mismo plan (reproducible)
✅ **Rotación Automática**: El número de plan determina la rotación de alimentos  
✅ **Sin Estado Persistente**: No necesita bases de datos de rotación
✅ **Variación Controlada**: Plan 1 ≠ Plan 2 ≠ Plan 3 ≠ Plan 4

---

## Cómo Funciona

### 1. Generación de Seed Determinista

```python
seed = generar_seed(
    cliente_nombre="Juan Pérez",
    cliente_peso=75.0,
    cliente_estatura=175.0,
    cliente_grasa_pct=18.0,
    cliente_objetivo="mantenimiento",
    plan_numero=1  # ← Esto varía por cada nuevo plan
)
```

**Fórmula:**
```
seed = MD5_hash(nombre + peso + estatura + grasa + objetivo + plan_numero) mod 2^32
```

**Resultado:**
- Plan 1 → seed = 3211915213
- Plan 2 → seed = 1718264824
- Plan 3 → seed = 57816635  
- Plan 4 → seed = 1252824562

### 2. Rotación de Alimentos

La función `obtener_lista_rotada()` hace tres cosas:

#### A. Excluir Alimentos
```
Plan 1: mantiene todos los alimentos
Plan 2: excluye 1 alimento determinista
Plan 3: excluye 2 alimentos deterministas
Plan 4: excluye 1-2 alimentos (patrón cíclico)
```

#### B. Mezclar (Shuffle)
Usa `Random(seed)` para reproducir el mismo orden cada vez.

#### C. Desplazar por plan_numero
```
Plan 1: sin desplazamiento
Plan 2: desplaza 1 elemento al final
Plan 3: desplaza 2 elementos al final
Plan 4: desplaza 3 elementos al final
```

### 3. Propagación a Todo el Plan

El `plan_numero` se pasa a través de todo el flujo:

```
ConstructorPlanNuevo.construir(cliente, plan_numero=2)
  ↓
selector.seleccionar_lista(..., plan_numero=2)
  ↓
obtener_lista_rotada(..., plan_numero=2)
```

---

## Flujo de Usuario

### Primera Evaluación (Hoy)

```
Cliente: Juan Pérez (ID: abc123)
Planes previos: 0
Plan generado: Plan #1

Desayuno: Pescado blanco + Avena
Almuerzo: Pechuga de pollo + Arroz
Comida: Salmon + Papa
Cena: Tilapia + Camote
```

### Segunda Evaluación (En 3 semanas)

```
Cliente: Juan Pérez (ID: abc123)
Planes previos: 1
Plan generado: Plan #2  ← plan_numero = 1 + 1 = 2

Desayuno: Salmon + Avena  ← ¡Cambió proteína!
Almuerzo: Tilapia + Tortilla  ← ¡Cambió carbo!
Comida: Carne magra + Papa ← ¡Cambió proteína!
Cena: Pechuga + Camote
```

### Tercera Evaluación (En 6 semanas)

```
Cliente: Juan Pérez (ID: abc123)
Planes previos: 2
Plan generado: Plan #3  ← plan_numero = 2 + 1 = 3

Desayuno: Pescado blanco + Pan integral  ← ¡Cambió de nuevo!
Almuerzo: Salmon + Arroz
Comida: Pechuga + Camote
Cena: Tilapia + Papa
```

---

## Obtención de plan_numero

El sistema obtiene automáticamente el número de plan desde la BD:

```python
# En ProcesadorEvaluacion.crear_cliente_interactivo()
stats = self.bd.obtener_estadisticas(cliente.id_cliente)
plan_numero = stats['total_planes'] + 1  # El siguiente plan
```

**Sin necesidad de que el usuario especifique nada.**

---

## Propiedades Matemáticas

### Determinismo

```
generar_seed(Juan, 75, 175, 18, mantenimiento, 1) = 3211915213
generar_seed(Juan, 75, 175, 18, mantenimiento, 1) = 3211915213  ✅ SIEMPRE IGUAL
```

### Variación

```
generar_seed(Juan, 75, 175, 18, mantenimiento, 1) = 3211915213
generar_seed(Juan, 75, 175, 18, mantenimiento, 2) = 1718264824  ✅ COMPLETAMENTE DIFERENTE
```

### Combinación (Multiple de 4)

Para planes mensuales (4 semanas), puedes usar:

```python
# Semana 1: Plan #1
plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1)

# Semana 2: Plan #2
plan = ConstructorPlanNuevo.construir(cliente, plan_numero=2)

# Semana 3: Plan #3
plan = ConstructorPlanNuevo.construir(cliente, plan_numero=3)

# Semana 4: Plan #4
plan = ConstructorPlanNuevo.construir(cliente, plan_numero=4)

# Siguiente mes: Cicla nuevamente a Plan #5 (similar a 1 pero diferente seed)
plan = ConstructorPlanNuevo.construir(cliente, plan_numero=5)
```

---

## Casos de Uso

### Caso 1: Seguimiento a 3 Semanas
**Objetivo:** El cliente regresa después de 3 semanas. Se genera un nuevo plan para verificar progreso.

```python
# El sistema obtiene automáticamente:
# Planes previos: 1
# plan_numero = 1 + 1 = 2
# Plan generado: Plan #2 (completamente diferente)
```

### Caso 2: Cambio de Objetivo
**Objetivo:** Cliente cambia de "mantenimiento" a "déficit".

```python
# El seed incluye el objetivo:
# generar_seed(..., objetivo="mantenimiento", plan_numero=3) = X
# generar_seed(..., objetivo="deficit", plan_numero=3) = Y  ← DIFERENTE
# El plan será automáticamente diferente
```

### Caso 3: Seguimiento Mensual
**Objetivo:** Generar 4 planes para el mes, todos diferentes pero dentro del mismo ciclo.

El sistema automáticamente incrementa plan_numero cada vez que se crea un plan.

---

## Testing

Para verificar que funciona:

```bash
# Test 1: Rotación de alimentos
python test_rotacion_alimentos.py

# Test 2: Debug de seeds y rotaciones
python test_debug_rotacion.py

# Test 3: Desviaciones de calórico
python test_deviations_actual.py
```

Esperado: Cada plan tendrá alimentos diferentes aunque el cliente tenga datos idénticos.

---

## Limitaciones Conocidas

1. **Listas pequeñas**: Con muy pocos alimentos disponibles (ej: 2), puede haber menos variación
2. **Cuota de alimentos**: Algunos alimentos pueden ser obligatorios (ej: proteína estructural mínima 80g)
3. **Ciclo**: Después del plan #4, el plan #5 será similar al plan #1 (pero con seed diferente)

---

## Configuración Futura

Para mayor control, se puede ajustar:

```python
# En obtener_lista_rotada():
porcentaje_variacion = 0.5  # Aumentar para mayor exclusión de alimentos
cantidad_desplazar = plan_numero - 1  # Ajustar el desplazamiento
```

---

**Fecha de Implementación:** Marzo 2026
**Estado:** ✅ Funcional y Testeado
**Compatibilidad:** GeneradorPDF, BD, y todo el flujo existente

