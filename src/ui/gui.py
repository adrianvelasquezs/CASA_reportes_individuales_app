"""Interfaz grafica (Tkinter) para la aplicacion de reportes de examenes."""

import os
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pandas as pd

from src.utils.cleaner import clean, build_cohort_student_summaries, sort_exam_key

MAX_FILES = 9
MAX_COHORTS = 3
MAX_ATTEMPTS_PER_COHORT = 3
FILENAME_PATTERN = re.compile(r"^\d+_\d+\.xlsx$")

INSTRUCTIONS = (
    "Los archivos deben ser Excel (.xlsx) con el formato de nombre:\n"
    "\n"
    "    <cohorte>_<presentacion>.xlsx\n"
    "\n"
    "Donde <cohorte> es el identificador numerico de la cohorte y\n"
    "<presentacion> es el numero de presentacion (1, 2 o 3).\n"
    "\n"
    "Ejemplos:  202510_1.xlsx  |  202520_2.xlsx  |  202610_3.xlsx\n"
    "\n"
    "Restricciones:\n"
    "  - Maximo 9 archivos en total.\n"
    "  - Maximo 3 cohortes distintas a la vez.\n"
    "  - Maximo 3 presentaciones por cohorte.\n"
    "  - No se permiten archivos duplicados."
)


class ExamReportApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Generador de Reportes de Examenes")
        self.minsize(700, 560)
        self.resizable(True, True)

        self._files: dict[str, str] = {}  # basename -> full path

        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        # --- Instructions panel ---
        instr_frame = ttk.LabelFrame(self, text="Instrucciones", padding=10)
        instr_frame.pack(fill="x", padx=10, pady=(10, 5))

        ttk.Label(
            instr_frame, text=INSTRUCTIONS, justify="left", wraplength=660
        ).pack(fill="x")

        # --- File upload section ---
        file_frame = ttk.LabelFrame(
            self, text="Archivos Excel (max 9)", padding=10
        )
        file_frame.pack(fill="both", expand=True, padx=10, pady=5)

        btn_row = ttk.Frame(file_frame)
        btn_row.pack(fill="x")

        self._btn_add = ttk.Button(
            btn_row, text="Agregar archivos\u2026", command=self._add_files
        )
        self._btn_add.pack(side="left")

        self._btn_remove = ttk.Button(
            btn_row, text="Quitar seleccionados", command=self._remove_selected
        )
        self._btn_remove.pack(side="left", padx=(8, 0))

        self._btn_clear = ttk.Button(
            btn_row, text="Limpiar todo", command=self._clear_files
        )
        self._btn_clear.pack(side="left", padx=(8, 0))

        # File list
        list_frame = ttk.Frame(file_frame)
        list_frame.pack(fill="both", expand=True, pady=(6, 0))

        self._file_list = tk.Listbox(list_frame, height=6, selectmode="extended")
        self._file_list.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(
            list_frame, orient="vertical", command=self._file_list.yview
        )
        scrollbar.pack(side="right", fill="y")
        self._file_list.config(yscrollcommand=scrollbar.set)

        # --- Output section ---
        out_frame = ttk.LabelFrame(
            self, text="Directorio de salida", padding=10
        )
        out_frame.pack(fill="x", padx=10, pady=5)

        self._output_var = tk.StringVar()
        ttk.Entry(
            out_frame, textvariable=self._output_var, state="readonly"
        ).pack(side="left", fill="x", expand=True)
        ttk.Button(
            out_frame, text="Examinar\u2026", command=self._browse_output
        ).pack(side="left", padx=(8, 0))

        # --- Process button ---
        self._btn_process = ttk.Button(
            self, text="Procesar y guardar", command=self._process
        )
        self._btn_process.pack(pady=10)

        # --- Status bar ---
        self._status_var = tk.StringVar(value="Listo.")
        ttk.Label(
            self, textvariable=self._status_var, anchor="w", relief="sunken"
        ).pack(fill="x", side="bottom", padx=10, pady=(0, 10))

    # ------------------------------------------------------------------
    # File management
    # ------------------------------------------------------------------
    def _add_files(self):
        paths = filedialog.askopenfilenames(
            title="Seleccionar archivos Excel de examenes",
            filetypes=[("Archivos Excel", "*.xlsx")],
        )
        if not paths:
            return

        for path in paths:
            basename = os.path.basename(path)

            if not FILENAME_PATTERN.match(basename):
                messagebox.showwarning(
                    "Nombre invalido",
                    f"'{basename}' no tiene el formato esperado "
                    "'<cohorte>_<presentacion>.xlsx' (ej. 202510_1.xlsx).",
                )
                continue

            if basename in self._files:
                messagebox.showwarning(
                    "Duplicado", f"'{basename}' ya esta cargado."
                )
                continue

            if len(self._files) >= MAX_FILES:
                messagebox.showwarning(
                    "Limite alcanzado",
                    f"Se permiten maximo {MAX_FILES} archivos.",
                )
                break

            error = self._validate_new_file(basename)
            if error:
                messagebox.showwarning("Error de validacion", error)
                continue

            self._files[basename] = path

        self._refresh_list()

    def _validate_new_file(self, basename: str) -> str | None:
        """Retorna un mensaje de error si agregar este archivo viola las restricciones."""
        cohort, attempt = sort_exam_key(basename)

        if attempt < 1 or attempt > MAX_ATTEMPTS_PER_COHORT:
            return (
                f"El numero de presentacion debe estar entre 1 y "
                f"{MAX_ATTEMPTS_PER_COHORT}."
            )

        existing_cohorts: set[int] = set()
        for name in self._files:
            c, _ = sort_exam_key(name)
            existing_cohorts.add(c)

        if cohort not in existing_cohorts and len(existing_cohorts) >= MAX_COHORTS:
            return (
                f"Se permiten maximo {MAX_COHORTS} cohortes distintas. "
                f"Cohortes actuales: {sorted(existing_cohorts)}."
            )

        for name in self._files:
            c, a = sort_exam_key(name)
            if c == cohort and a == attempt:
                return (
                    f"Ya hay un archivo de presentacion {attempt} "
                    f"para la cohorte {cohort} ({name})."
                )

        return None

    def _remove_selected(self):
        selection = self._file_list.curselection()
        if not selection:
            return
        names = [self._file_list.get(i) for i in selection]
        for name in names:
            self._files.pop(name, None)
        self._refresh_list()

    def _clear_files(self):
        self._files.clear()
        self._refresh_list()

    def _refresh_list(self):
        self._file_list.delete(0, "end")
        for name in sorted(self._files, key=sort_exam_key):
            self._file_list.insert("end", name)
        self._status_var.set(f"{len(self._files)} archivo(s) cargado(s).")

    # ------------------------------------------------------------------
    # Output directory
    # ------------------------------------------------------------------
    def _browse_output(self):
        path = filedialog.askdirectory(title="Seleccionar directorio de salida")
        if path:
            self._output_var.set(path)

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def _process(self):
        if not self._files:
            messagebox.showerror(
                "Sin archivos",
                "Por favor agregue al menos un archivo Excel.",
            )
            return

        output_dir = self._output_var.get()
        if not output_dir:
            messagebox.showerror(
                "Sin directorio",
                "Por favor seleccione un directorio de salida.",
            )
            return

        self._btn_process.config(state="disabled")
        self._status_var.set("Procesando\u2026")

        threading.Thread(
            target=self._run_pipeline,
            args=(dict(self._files), output_dir),
            daemon=True,
        ).start()

    def _run_pipeline(self, files: dict[str, str], output_dir: str):
        try:
            clean_data: dict[str, pd.DataFrame] = {}
            for basename, path in files.items():
                raw = pd.read_excel(path)
                clean_data[basename] = clean(raw)

            summaries = build_cohort_student_summaries(clean_data)

            if not summaries:
                self.after(
                    0,
                    lambda: messagebox.showwarning(
                        "Sin resultados",
                        "No se pudieron generar resumenes con los archivos proporcionados.",
                    ),
                )
                return

            os.makedirs(output_dir, exist_ok=True)
            saved: list[str] = []
            for cohort_id, df in sorted(summaries.items()):
                out_path = os.path.join(output_dir, f"cohorte_{cohort_id}.xlsx")
                df.to_excel(out_path, index=False)
                saved.append(f"cohorte_{cohort_id}.xlsx")

            msg = (
                f"Se guardaron {len(saved)} archivo(s):\n" + "\n".join(saved)
            )
            self.after(0, lambda: messagebox.showinfo("Completado", msg))
            self.after(
                0,
                lambda: self._status_var.set(
                    f"Completado — {len(saved)} archivo(s) guardado(s)."
                ),
            )

        except Exception as exc:
            self.after(
                0, lambda: messagebox.showerror("Error", str(exc))
            )
            self.after(
                0,
                lambda: self._status_var.set("Error durante el procesamiento."),
            )

        finally:
            self.after(
                0, lambda: self._btn_process.config(state="normal")
            )
