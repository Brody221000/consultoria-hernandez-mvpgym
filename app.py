"""
MVP GYMS - Interfaz Gráfica Tkinter
Sistema de gestión de clientes y generación de planes nutricionales.
"""

import tkinter as tk
from tkinter import ttk, messagebox
from datetime import datetime
import os
import sys

# Agregar path del módulo principal
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from MVPGYMS import (
    ClienteEvaluacion,
    MotorNutricional,
    ConstructorPlanNuevo,
    FACTORES_ACTIVIDAD,
    OBJETIVOS_VALIDOS,
    NIVELES_ACTIVIDAD
)
from generador_pdf import generar_pdf
from gestor_registros import guardar_evaluacion, obtener_historial


class App:
    """Aplicación principal MVP GYMS con interfaz Tkinter."""
    
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("MVP GYMS - Sistema de Evaluación Nutricional")
        self.root.geometry("600x700")
        self.root.resizable(False, False)
        
        # Variables de control
        self.var_id_cliente = tk.StringVar()
        self.var_nombre = tk.StringVar()
        self.var_edad = tk.StringVar()
        self.var_peso = tk.StringVar()
        self.var_estatura = tk.StringVar()
        self.var_grasa = tk.StringVar()
        self.var_actividad = tk.StringVar(value="moderada")
        self.var_objetivo = tk.StringVar(value="mantenimiento")
        
        # Crear interfaz
        self._crear_interfaz()
    
    def _crear_interfaz(self):
        """Construye todos los elementos de la interfaz."""
        
        # =========================================
        # FRAME: Gestión de Cliente (parte superior)
        # =========================================
        frame_cliente = ttk.LabelFrame(self.root, text="Gestión de Cliente", padding=10)
        frame_cliente.pack(fill="x", padx=10, pady=5)
        
        # Fila ID Cliente
        ttk.Label(frame_cliente, text="ID Cliente:").grid(row=0, column=0, sticky="w", padx=5, pady=5)
        entry_id = ttk.Entry(frame_cliente, textvariable=self.var_id_cliente, width=30)
        entry_id.grid(row=0, column=1, sticky="w", padx=5, pady=5)
        
        # Botones de gestión
        frame_botones_cliente = ttk.Frame(frame_cliente)
        frame_botones_cliente.grid(row=0, column=2, columnspan=2, padx=10)
        
        btn_nuevo = ttk.Button(
            frame_botones_cliente, 
            text="Nuevo Cliente", 
            command=self._nuevo_cliente,
            width=15
        )
        btn_nuevo.pack(side="left", padx=5)
        
        btn_reevaluar = ttk.Button(
            frame_botones_cliente, 
            text="Reevaluar Cliente", 
            command=self._reevaluar_cliente,
            width=15
        )
        btn_reevaluar.pack(side="left", padx=5)
        
        # =========================================
        # FRAME: Datos del Cliente
        # =========================================
        frame_datos = ttk.LabelFrame(self.root, text="Datos de Evaluación", padding=10)
        frame_datos.pack(fill="x", padx=10, pady=5)
        
        # Nombre
        ttk.Label(frame_datos, text="Nombre:").grid(row=0, column=0, sticky="w", padx=5, pady=5)
        ttk.Entry(frame_datos, textvariable=self.var_nombre, width=40).grid(row=0, column=1, columnspan=3, sticky="w", padx=5, pady=5)
        
        # Edad
        ttk.Label(frame_datos, text="Edad (años):").grid(row=1, column=0, sticky="w", padx=5, pady=5)
        ttk.Entry(frame_datos, textvariable=self.var_edad, width=15).grid(row=1, column=1, sticky="w", padx=5, pady=5)
        
        # Peso
        ttk.Label(frame_datos, text="Peso (kg):").grid(row=1, column=2, sticky="w", padx=5, pady=5)
        ttk.Entry(frame_datos, textvariable=self.var_peso, width=15).grid(row=1, column=3, sticky="w", padx=5, pady=5)
        
        # Estatura
        ttk.Label(frame_datos, text="Estatura (cm):").grid(row=2, column=0, sticky="w", padx=5, pady=5)
        ttk.Entry(frame_datos, textvariable=self.var_estatura, width=15).grid(row=2, column=1, sticky="w", padx=5, pady=5)
        
        # Grasa corporal
        ttk.Label(frame_datos, text="Grasa corporal (%):").grid(row=2, column=2, sticky="w", padx=5, pady=5)
        ttk.Entry(frame_datos, textvariable=self.var_grasa, width=15).grid(row=2, column=3, sticky="w", padx=5, pady=5)
        
        # Nivel de actividad
        ttk.Label(frame_datos, text="Nivel de Actividad:").grid(row=3, column=0, sticky="w", padx=5, pady=5)
        combo_actividad = ttk.Combobox(
            frame_datos, 
            textvariable=self.var_actividad,
            values=list(NIVELES_ACTIVIDAD),
            state="readonly",
            width=15
        )
        combo_actividad.grid(row=3, column=1, sticky="w", padx=5, pady=5)
        
        # Objetivo
        ttk.Label(frame_datos, text="Objetivo:").grid(row=3, column=2, sticky="w", padx=5, pady=5)
        combo_objetivo = ttk.Combobox(
            frame_datos,
            textvariable=self.var_objetivo,
            values=list(OBJETIVOS_VALIDOS),
            state="readonly",
            width=15
        )
        combo_objetivo.grid(row=3, column=3, sticky="w", padx=5, pady=5)
        
        # =========================================
        # FRAME: Acciones
        # =========================================
        frame_acciones = ttk.Frame(self.root, padding=10)
        frame_acciones.pack(fill="x", padx=10, pady=10)
        
        btn_generar = ttk.Button(
            frame_acciones,
            text="Generar Plan Nutricional",
            command=self._generar_plan,
            width=30
        )
        btn_generar.pack(pady=10)
        
        btn_limpiar = ttk.Button(
            frame_acciones,
            text="Limpiar Campos",
            command=self._limpiar_campos,
            width=20
        )
        btn_limpiar.pack(pady=5)
        
        # =========================================
        # FRAME: Resultados
        # =========================================
        frame_resultados = ttk.LabelFrame(self.root, text="Resultados", padding=10)
        frame_resultados.pack(fill="both", expand=True, padx=10, pady=5)
        
        # Text widget con scrollbar
        self.txt_resultados = tk.Text(frame_resultados, height=15, wrap="word", state="disabled")
        scrollbar = ttk.Scrollbar(frame_resultados, orient="vertical", command=self.txt_resultados.yview)
        self.txt_resultados.configure(yscrollcommand=scrollbar.set)
        
        self.txt_resultados.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
    
    def _nuevo_cliente(self):
        """
        Genera un nuevo ID de cliente automático y limpia los campos.
        Formato: CL + timestamp (ej: CL202603021845)
        """
        # Generar ID: CL + fecha + hora (YYYYMMDDHHmm)
        timestamp = datetime.now().strftime("%Y%m%d%H%M")
        nuevo_id = f"CL{timestamp}"
        
        # Establecer ID y limpiar campos
        self.var_id_cliente.set(nuevo_id)
        self._limpiar_campos_evaluacion()
        
        self._mostrar_mensaje(f"Nuevo cliente creado: {nuevo_id}\nComplete los datos de evaluación.")
    
    def _reevaluar_cliente(self):
        """
        Carga la última evaluación de un cliente existente.
        Lee el ID del campo y busca en el historial.
        """
        id_cliente = self.var_id_cliente.get().strip()
        
        if not id_cliente:
            messagebox.showerror("Error", "Ingrese el ID del cliente a reevaluar.")
            return
        
        # Obtener historial del cliente
        historial = obtener_historial(id_cliente)
        
        if not historial:
            messagebox.showerror(
                "Cliente no encontrado",
                f"No se encontró historial para el cliente: {id_cliente}\n\n"
                "Verifique el ID o use 'Nuevo Cliente' para crear uno."
            )
            return
        
        # Cargar la evaluación más reciente (primera en la lista, ya ordenada)
        ultima_evaluacion = historial[0]
        
        # Cargar datos en los campos
        self.var_nombre.set(ultima_evaluacion.get('nombre', ''))
        self.var_edad.set(str(ultima_evaluacion.get('edad', '')))
        self.var_peso.set(str(ultima_evaluacion.get('peso', '')))
        self.var_grasa.set(str(ultima_evaluacion.get('grasa', '')))
        self.var_objetivo.set(ultima_evaluacion.get('objetivo', 'mantenimiento'))
        
        # Estatura no está en el historial actual, dejar en blanco
        self.var_estatura.set('')
        
        # Mostrar información
        fecha_eval = ultima_evaluacion.get('fecha', 'N/A')
        if fecha_eval != 'N/A':
            try:
                fecha_dt = datetime.fromisoformat(fecha_eval)
                fecha_str = fecha_dt.strftime("%d/%m/%Y %H:%M")
            except:
                fecha_str = fecha_eval
        else:
            fecha_str = "N/A"
        
        self._mostrar_mensaje(
            f"Cliente cargado: {id_cliente}\n"
            f"Nombre: {ultima_evaluacion.get('nombre', 'N/A')}\n"
            f"Última evaluación: {fecha_str}\n"
            f"Peso anterior: {ultima_evaluacion.get('peso', 'N/A')} kg\n"
            f"Objetivo: {ultima_evaluacion.get('objetivo', 'N/A')}\n"
            f"Kcal objetivo anterior: {ultima_evaluacion.get('kcal_objetivo', 'N/A'):.0f}\n\n"
            f"Total de evaluaciones: {len(historial)}\n\n"
            "Complete/actualice los datos y genere un nuevo plan."
        )
    
    def _generar_plan(self):
        """
        Valida datos, genera el plan nutricional, guarda evaluación y genera PDF.
        """
        # Validar campos
        if not self._validar_campos():
            return
        
        try:
            # Crear cliente
            cliente = ClienteEvaluacion(
                id_cliente=self.var_id_cliente.get().strip(),
                nombre=self.var_nombre.get().strip(),
                edad=int(self.var_edad.get()),
                peso_kg=float(self.var_peso.get()),
                estatura_cm=float(self.var_estatura.get()),
                grasa_corporal_pct=float(self.var_grasa.get()),
                nivel_actividad=self.var_actividad.get(),
                objetivo=self.var_objetivo.get(),
                factor_actividad=FACTORES_ACTIVIDAD.get(self.var_actividad.get(), 1.55)
            )
            
            # Calcular motor nutricional
            cliente = MotorNutricional.calcular_motor(cliente)
            
            # Mostrar cálculos iniciales
            self._mostrar_mensaje(
                f"Procesando cliente: {cliente.nombre}\n"
                f"ID: {cliente.id_cliente}\n\n"
                f"Cálculos del Motor Nutricional:\n"
                f"  - Masa magra: {cliente.masa_magra:.1f} kg\n"
                f"  - TMB (Katch-McArdle): {cliente.tmb:.0f} kcal\n"
                f"  - GET: {cliente.get_total:.0f} kcal\n"
                f"  - Kcal objetivo ({cliente.objetivo}): {cliente.kcal_objetivo:.0f} kcal\n\n"
                f"Macros diarios:\n"
                f"  - Proteína: {cliente.proteina_g:.0f}g\n"
                f"  - Grasas: {cliente.grasa_g:.0f}g\n"
                f"  - Carbohidratos: {cliente.carbs_g:.0f}g\n\n"
                "Generando plan nutricional..."
            )
            self.root.update()
            
            # Generar plan
            plan = ConstructorPlanNuevo.construir(cliente, plan_numero=1)
            
            # Guardar evaluación en registros
            ruta_registro = guardar_evaluacion(cliente, plan)
            
            # Generar PDF
            ruta_pdf = generar_pdf(cliente, plan)
            
            # Mostrar resultado final
            self._mostrar_mensaje(
                f"PLAN GENERADO EXITOSAMENTE\n"
                f"{'='*40}\n\n"
                f"Cliente: {cliente.nombre}\n"
                f"ID: {cliente.id_cliente}\n"
                f"Objetivo: {cliente.objetivo}\n\n"
                f"Kcal objetivo: {cliente.kcal_objetivo:.0f} kcal/día\n\n"
                f"Distribución por comida:\n"
            )
            
            # Agregar detalle de comidas
            for comida in ['desayuno', 'almuerzo', 'comida', 'cena']:
                if comida in plan:
                    datos_comida = plan[comida]
                    self._agregar_texto(
                        f"\n{comida.upper()}:\n"
                        f"  Kcal: {datos_comida.get('kcal_real', 0):.0f}\n"
                        f"  Alimentos: {', '.join(datos_comida.get('alimentos', {}).keys())}\n"
                    )
            
            self._agregar_texto(
                f"\n{'='*40}\n"
                f"Archivos generados:\n"
                f"  - PDF: {ruta_pdf}\n"
                f"  - Registro: {ruta_registro}\n"
            )
            
            messagebox.showinfo(
                "Plan Generado",
                f"Plan nutricional generado exitosamente.\n\n"
                f"PDF guardado en:\n{ruta_pdf}"
            )
            
        except Exception as e:
            messagebox.showerror("Error", f"Error al generar el plan:\n{str(e)}")
            import traceback
            traceback.print_exc()
    
    def _validar_campos(self) -> bool:
        """Valida que todos los campos requeridos estén completos y correctos."""
        errores = []
        
        # ID Cliente
        if not self.var_id_cliente.get().strip():
            errores.append("ID Cliente es requerido. Use 'Nuevo Cliente' para generar uno.")
        
        # Nombre
        if not self.var_nombre.get().strip():
            errores.append("Nombre es requerido.")
        
        # Edad
        try:
            edad = int(self.var_edad.get())
            if edad < 15 or edad > 100:
                errores.append("Edad debe estar entre 15 y 100 años.")
        except ValueError:
            errores.append("Edad debe ser un número entero.")
        
        # Peso
        try:
            peso = float(self.var_peso.get())
            if peso < 30 or peso > 300:
                errores.append("Peso debe estar entre 30 y 300 kg.")
        except ValueError:
            errores.append("Peso debe ser un número válido.")
        
        # Estatura
        try:
            estatura = float(self.var_estatura.get())
            if estatura < 100 or estatura > 250:
                errores.append("Estatura debe estar entre 100 y 250 cm.")
        except ValueError:
            errores.append("Estatura debe ser un número válido.")
        
        # Grasa corporal
        try:
            grasa = float(self.var_grasa.get())
            if grasa < 3 or grasa > 60:
                errores.append("Grasa corporal debe estar entre 3% y 60%.")
        except ValueError:
            errores.append("Grasa corporal debe ser un número válido.")
        
        # Mostrar errores si los hay
        if errores:
            messagebox.showerror("Datos incompletos", "\n".join(errores))
            return False
        
        return True
    
    def _limpiar_campos(self):
        """Limpia todos los campos incluyendo ID."""
        self.var_id_cliente.set('')
        self._limpiar_campos_evaluacion()
        self._mostrar_mensaje("Campos limpiados. Use 'Nuevo Cliente' para comenzar.")
    
    def _limpiar_campos_evaluacion(self):
        """Limpia solo los campos de evaluación (no el ID)."""
        self.var_nombre.set('')
        self.var_edad.set('')
        self.var_peso.set('')
        self.var_estatura.set('')
        self.var_grasa.set('')
        self.var_actividad.set('moderada')
        self.var_objetivo.set('mantenimiento')
    
    def _mostrar_mensaje(self, mensaje: str):
        """Muestra un mensaje en el área de resultados (reemplazando contenido)."""
        self.txt_resultados.configure(state="normal")
        self.txt_resultados.delete(1.0, tk.END)
        self.txt_resultados.insert(tk.END, mensaje)
        self.txt_resultados.configure(state="disabled")
    
    def _agregar_texto(self, texto: str):
        """Agrega texto al área de resultados (sin reemplazar)."""
        self.txt_resultados.configure(state="normal")
        self.txt_resultados.insert(tk.END, texto)
        self.txt_resultados.configure(state="disabled")


def main():
    """Punto de entrada principal de la aplicación."""
    root = tk.Tk()
    app = App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
