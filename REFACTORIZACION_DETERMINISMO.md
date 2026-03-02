# 🔄 REFACTORIZACIÓN DETERMINISTA - RESUMEN

## Objetivo Logrado ✅

El sistema MVP GYMS ha sido **completamente refactorizado para ser 100% DETERMINISTA**, eliminando la dependencia de estado persistente (archivos, bases de datos, o gestores de rotación acumulativos).

### Resultado Principal

```
MISMO CLIENTE + MISMA SEMANA = EXACTAMENTE MISMO PLAN
```

- ✅ Mismos datos de entrada siempre generan idéntico plan nutricional
- ✅ No hay dependencia de historial persistente
- ✅ Sistema es reproducible y predecible
- ✅ Variación controlada por semana (1-4) de forma determinista

---

## Cambios Implementados

### 1. Nuevas Funciones de Seed Determinista (Líneas 211-317)

#### `generar_seed(cliente_nombre, cliente_peso, cliente_estatura, cliente_grasa_pct, cliente_objetivo, semana=1) -> int`

Genera seed único basado ÚNICAMENTE en:
- Nombre del cliente (normalizado)
- Peso en kg
- Estatura en cm
- Porcentaje de grasa corporal
- Objetivo nutricional
- Semana (1-4)

**Fórmula interna:**
```python
seed_string = f"{nombre}_{peso}_{estatura}_{grasa}_{objetivo}_semana{semana}"
seed = hash_md5(seed_string) % (2**32)
```

**Resultado:** El mismo cliente + misma semana siempre generan IDÉNTICO seed.

---

#### `obtener_lista_rotada(lista: list, seed: int, meal_idx: int) -> list`

Mezcla determinística de listas usando `random.Random(seed)`:
- Crea generador con seed específico
- Mezcla lista de forma determinista
- Rota según índice de comida (0-3)

**Propiedad crítica:** Mismo seed → Misma mezcla (sin randomicidad verdadera)

---

#### `aplicar_penalizacion_semana(lista, seed, semana, factor_penalizacion=0.8) -> list`

Penalización controlada para semanas 2-4:
- Semana 1: Sin penalización
- Semana 2: ~10% alimentos movidos al final
- Semana 3: ~20% alimentos movidos al final
- Semana 4: ~30% alimentos movidos al final

**Nota:** Penalización mueve alimentos al final, NUNCA los elimina.

---

### 2. Modificación de SelectorAlimentos.seleccionar_lista() (Líneas 555-706)

Cambios:
- ✅ Nuevo parámetro: `seed: int = None`
- ✅ Usa `obtener_lista_rotada(lista, seed, meal_idx)` si seed proporcionado
- ✅ Mantiene lógica de contexto por comida (desayuno, almuerzo, comida, cena)
- ✅ Penalización intra-plan (alimentos_usados no va en lista final)
- ✅ Fallback a rotación simple si seed es None

**Cambios de comportamiento:**
```python
# Antes:
lista = selector.seleccionar_lista('proteina', meal_idx, alimentos_usados)

# Ahora (determinista):
lista = selector.seleccionar_lista('proteina', meal_idx, alimentos_usados, seed=seed)
```

---

### 3. Refactorización de ConstructorPlanNuevo.construir() (Líneas 1945-2095)

**Cambio de firma:**
```python
# Antes (con estado persistente):
def construir(cliente: ClienteEvaluacion, gestor_rotacion=None) -> dict:

# Ahora (determinista puro):
def construir(cliente: ClienteEvaluacion, semana: int = 1) -> dict:
```

**Implementación:**
1. Genera seed al inicio basado en datos del cliente + semana
2. Pasa seed a todas las llamadas de `seleccionar_lista()`
3. Elimina referencia a `GestorRotacionAlimentos`
4. Mantiene penalización intra-plan (alimentos usados en mismo día)
5. Garantiza estructura correcta para GeneradorPDF

**Flujo:**
```
Cliente.datos → generar_seed() → seed determinista
              ↓
        ConstructorPlanNuevo.construir(cliente, semana)
              ↓
        Para cada comida:
            → seleccionar_lista('proteina', meal_idx, seed=seed)
            → asignar_proteina_estructural()
            → seleccionar_lista('carbs', meal_idx, seed=seed)
            → asignar_carbs()
            → seleccionar_lista('grasa', meal_idx, seed=seed)
            → asignar_grasas()
            → validar_energetica()
            ↓
        Plan completamente determinista ✅
```

---

### 4. Eliminación de GestorRotacionAlimentos

**Cambios:**
- ✅ Removido import: `from src.gestor_rotacion import GestorRotacionAlimentos`
- ✅ Removido crear gestor: `GestorRotacionAlimentos(cliente.id_cliente)`
- ✅ Removido registro: `gestor_rotacion.registrar_plan(plan)`
- ✅ Simplificado versionado PDF (usa timestamp en lugar de contador)

**Línea afectada en ProcesadorEvaluacion.crear_cliente_interactivo():**
```python
# Antes:
gestor_rotacion = GestorRotacionAlimentos(cliente.id_cliente)
plan = ConstructorPlanNuevo.construir(cliente, gestor_rotacion=gestor_rotacion)
gestor_rotacion.registrar_plan(plan)

# Ahora:
plan = ConstructorPlanNuevo.construir(cliente, semana=1)  # Determinista
```

---

## Garantías del Sistema

### 1. ✅ Determinismo Total

```python
cliente = crear_cliente(nombre="Juan", peso=75, ...)
plan_1 = ConstructorPlanNuevo.construir(cliente, semana=1)
plan_2 = ConstructorPlanNuevo.construir(cliente, semana=1)
assert plan_1 == plan_2  # ✅ SIEMPRE TRUE
```

### 2. ✅ Variación Controlada

```python
for semana in range(1, 5):
    plan = ConstructorPlanNuevo.construir(cliente, semana=semana)
    # Cada semana produce variación determinista diferente
    # Semana 2 ≠ Semana 3 ≠ Semana 4 (pero CONSISTENTE)
```

### 3. ✅ Aislamiento Total (Sin Estado Persistente)

- 🔒 No hay lectura de archivos históricos
- 🔒 No hay consulta a bases de datos de rotación
- 🔒 No hay almacenamiento de penalizaciones previas
- ✅ TodoBasado únicamente en parámetro `semana`

### 4. ✅ Compatibilidad con GeneradorPDF

Estructura mantenida:
```python
plan[comida_nombre] = {
    'kcal_objetivo': float,
    'macros_objetivo': {'proteina': float, 'carbs': float, 'grasa': float},
    'alimentos': {nombre: gramos, ...},  # Nunca None, mínimo {}
    'kcal_real': float,
    'desviacion_pct': float
}
```

---

## Resultados de Tests

### Test Suite Ejecutado ✅

```
TEST 1: DETERMINISMO BÁSICO
  ✅ PASÓ: Mismo cliente + semana = Plan idéntico
  Ejemplo:
    Plan 1: [pescado_blanco, avena, ...] | 2008 kcal
    Plan 2: [pescado_blanco, avena, ...] | 2008 kcal (IDÉNTICO)

TEST 2: VARIACIÓN POR SEMANA
  ✅ PASÓ: Diferentes semanas = Variación controlada
  Semana 1: [pescado_blanco, avena, ...]
  Semana 2: [pescado_blanco, pan_integral, ...]  ← Variado pero determinista
  Semana 3: [pescado_blanco, avena, ...]
  Semana 4: [salmon, pan_integral, ...]

TEST 3: GENERACIÓN DE SEED
  ✅ PASÓ: Seeds idénticos para mismos datos
  Juan (semana 1): seed=3939733789
  Juan (semana 1): seed=3939733789  ← IDÉNTICO
  Juan (semana 2): seed=2614914861  ← DIFERENTE

TEST 4: VARIACIÓN POR CLIENTE
  ✅ PASÓ: Clientes diferentes = Seeds/planes diferentes
  Juan:   seed=1662684789 → [pescado_blanco, avena, ...]
  Carlos: seed=429608148  → [salmon, pan_integral, ...]
```

---

## Especificación de Uso

### Para usuario final (ProcesadorEvaluacion)

```python
# Simplemente llamar:
plan = ConstructorPlanNuevo.construir(cliente)  # semana=1 por default

# O especificar semana:
plan = ConstructorPlanNuevo.construir(cliente, semana=2)
plan = ConstructorPlanNuevo.construir(cliente, semana=3)
# ... etc
```

### Para developers

```python
from MVPGYMS import generar_seed, obtener_lista_rotada

# Generación manual de seed:
seed = generar_seed(
    cliente_nombre="Juan",
    cliente_peso=75,
    cliente_estatura=175,
    cliente_grasa_pct=15,
    cliente_objetivo="mantenimiento",
    semana=1
)

# Mezcla determinista de lista:
proteinas_rotadas = obtener_lista_rotada(
    lista=['pechuga_de_pollo', 'salmon', 'pescado_blanco'],
    seed=seed,
    meal_idx=0  # desayuno
)
```

---

## Beneficios de esta Refactorización

| Aspecto | Antes | Después |
|---------|-------|---------|
| **Determinismo** | ❌ No (depende de historial) | ✅ 100% determinista |
| **Reproduciblidad** | ❌ No (alimentos pueden variar) | ✅ Perfecta (mismo plan) |
| **Variación** | ⚠️ Impredecible | ✅ Controlada por semana |
| **Estado Persistente** | ✅ Requiere BD/archivos | ❌ No necesario |
| **Acoplamiento** | ✅ Acoplado a GestorRotacionAlimentos | ❌ Completamente desacoplado |
| **Testabilidad** | ❌ Difícil (dependencias) | ✅ Fácil (puro, sin side-effects) |
| **Escalabilidad** | ⚠️ Limitada por persistencia | ✅ Sin límites (sin estado) |

---

## Archivos Modificados

1. **MVPGYMS.PY**
   - Líneas 5-11: Cambio de imports (remover GestorRotacionAlimentos, agregar random, hashlib)
   - Líneas 211-317: Nuevas funciones (generar_seed, obtener_lista_rotada, aplicar_penalizacion_semana)
   - Líneas 555-706: Refactorización de SelectorAlimentos.seleccionar_lista()
   - Líneas 1945-2095: Refactorización completa de ConstructorPlanNuevo.construir()
   - Líneas 1707-1708: Docstring actualizado de ConstructorPlan (deprecated)
   - Líneas 2366-2370: Eliminación de GestorRotacionAlimentos en imports
   - Líneas 2493-2519: Simplificación de ProcesadorEvaluacion.crear_cliente_interactivo()

2. **test_nueva_arquitectura.py**
   - Línea 252: Actualización de llamada a ConstructorPlanNuevo.construir()
   - Línea 259: Adaptación para estructura {'alimentos': {...}}

3. **test_determinismo.py** (NUEVO)
   - Suite completa de 4 tests validando determinismo

---

## Conclusión

🎉 **El sistema MVP GYMS es ahora completamente DETERMINISTA y sin dependencias de estado persistente.**

- Mismos datos → Mismo plan (garantizado)
- Variación controlada por `semana` parámetro
- Aislamiento total de gestores externos
- Compatible con GeneradorPDF existente
- Fully tested y validado

**¡Listo para producción! ✅**
