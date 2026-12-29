import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import ctypes
import os
import threading
import time


# ============================================================
# ЗАМЕР ПАМЯТИ
# ============================================================

def get_memory_mb():
    """Замер памяти через psutil или Windows API"""
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    except ImportError:
        pass
    try:
        import ctypes.wintypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.wintypes.DWORD),
                ("PageFaultCount", ctypes.wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        GetCurrentProcess = ctypes.windll.kernel32.GetCurrentProcess
        GetCurrentProcess.restype = ctypes.wintypes.HANDLE

        GetProcessMemoryInfo = ctypes.windll.psapi.GetProcessMemoryInfo
        GetProcessMemoryInfo.argtypes = [
            ctypes.wintypes.HANDLE,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            ctypes.wintypes.DWORD
        ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        if GetProcessMemoryInfo(GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return counters.WorkingSetSize / (1024 * 1024)
    except Exception:
        pass
    return 0.0


# ============================================================
# ОБЁРТКА ДЛЯ C++ МОДУЛЯ
# ============================================================

class SortMetrics(ctypes.Structure):
    _fields_ = [
        ("split_time_ms", ctypes.c_double),
        ("merge_time_ms", ctypes.c_double),
        ("total_rows", ctypes.c_longlong),
        ("output_rows", ctypes.c_longlong),
        ("temp_files_count", ctypes.c_int),
        ("chunk_size", ctypes.c_longlong),
        ("success", ctypes.c_int),
        ("error_msg", ctypes.c_char * 256),
    ]


class CppSortLib:
    def __init__(self, lib_path):
        self.lib = ctypes.CDLL(lib_path)
        self.lib.externalSort.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_int, ctypes.c_longlong,
            ctypes.POINTER(SortMetrics)
        ]
        self.lib.externalSort.restype = ctypes.c_int
        self.lib.checkSorted.argtypes = [
            ctypes.c_char_p, ctypes.c_int,
            ctypes.POINTER(ctypes.c_longlong),
            ctypes.POINTER(ctypes.c_int)
        ]
        self.lib.checkSorted.restype = ctypes.c_int
        self.lib.readHead.argtypes = [
            ctypes.c_char_p, ctypes.c_int,
            ctypes.c_char_p, ctypes.c_int
        ]
        self.lib.readHead.restype = ctypes.c_int

    def sort(self, input_path, output_path, sort_key, chunk_size):
        metrics = SortMetrics()
        self.lib.externalSort(
            input_path.encode('utf-8'),
            output_path.encode('utf-8'),
            sort_key, chunk_size,
            ctypes.byref(metrics)
        )
        return {
            'success': metrics.success == 1,
            'split_time_ms': metrics.split_time_ms,
            'merge_time_ms': metrics.merge_time_ms,
            'total_rows': metrics.total_rows,
            'output_rows': metrics.output_rows,
            'temp_files_count': metrics.temp_files_count,
            'chunk_size': metrics.chunk_size,
            'error_msg': metrics.error_msg.decode('utf-8', errors='ignore')
        }

    def check(self, path, sort_key):
        rows = ctypes.c_longlong()
        is_sorted = ctypes.c_int()
        ok = self.lib.checkSorted(path.encode('utf-8'), sort_key,
                                  ctypes.byref(rows), ctypes.byref(is_sorted))
        if ok:
            return rows.value, bool(is_sorted.value)
        return 0, False

    def head(self, path, n):
        buf = ctypes.create_string_buffer(1024 * 1024)
        nbytes = self.lib.readHead(path.encode('utf-8'), n, buf, 1024 * 1024)
        if nbytes <= 0:
            return []
        data = buf.raw[:nbytes]
        return data.decode('utf-8', errors='ignore').strip().split('\n')

    def destroy(self):
        pass


# ============================================================
# ОБЁРТКА ДЛЯ PYTHON МОДУЛЯ
# ============================================================

class PySortLib:
    def __init__(self):
        import external_sort
        self.mod = external_sort

    def sort(self, input_path, output_path, sort_key, chunk_size):
        return self.mod.external_sort(input_path, output_path, sort_key, chunk_size)

    def check(self, path, sort_key):
        return self.mod.check_sorted(path, sort_key)

    def head(self, path, n):
        return self.mod.read_head(path, n)

    def destroy(self):
        pass


# ============================================================
# GUI
# ============================================================

KEY_NAMES = [
    "id (номер транзакции)",
    "date (дата)",
    "amount (сумма)",
    "category (категория)",
    "description (описание)"
]


class SortGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Внешняя сортировка больших файлов")
        self.root.geometry("900x700")

        self.sort_lib = None
        self.current_module = tk.StringVar(value="cpp")
        self.sort_key = tk.IntVar(value=0)
        self.input_file = tk.StringVar(value="data.csv")
        self.output_file = tk.StringVar(value="sorted.txt")
        self.chunk_size = tk.StringVar(value="200000")
        self.is_running = False

        self.setup_ui()
        self.switch_module("cpp")

    def setup_ui(self):
        # ===== МОДУЛЬ =====
        module_frame = tk.LabelFrame(self.root, text="Модуль сортировки", padx=10, pady=5)
        module_frame.pack(fill=tk.X, padx=10, pady=5)
        self.rb_cpp = tk.Radiobutton(module_frame, text="C++ (external_sort.dll)",
                                     variable=self.current_module, value="cpp",
                                     command=lambda: self.switch_module("cpp"))
        self.rb_cpp.pack(side=tk.LEFT, padx=10)
        self.rb_py = tk.Radiobutton(module_frame, text="Python (external_sort.py)",
                                    variable=self.current_module, value="python",
                                    command=lambda: self.switch_module("python"))
        self.rb_py.pack(side=tk.LEFT, padx=10)

        # ===== ФАЙЛЫ =====
        file_frame = tk.LabelFrame(self.root, text="Файлы", padx=10, pady=5)
        file_frame.pack(fill=tk.X, padx=10, pady=5)
        tk.Label(file_frame, text="Входной:").grid(row=0, column=0, sticky='w')
        tk.Entry(file_frame, textvariable=self.input_file, width=50).grid(row=0, column=1, padx=5)
        tk.Button(file_frame, text="Обзор...", command=self.browse_input).grid(row=0, column=2)
        tk.Label(file_frame, text="Выходной:").grid(row=1, column=0, sticky='w')
        tk.Entry(file_frame, textvariable=self.output_file, width=50).grid(row=1, column=1, padx=5)
        tk.Button(file_frame, text="Обзор...", command=self.browse_output).grid(row=1, column=2)

        # ===== ПАРАМЕТРЫ =====
        params_frame = tk.LabelFrame(self.root, text="Параметры", padx=10, pady=5)
        params_frame.pack(fill=tk.X, padx=10, pady=5)
        tk.Label(params_frame, text="Ключ сортировки:").grid(row=0, column=0, sticky='w')
        self.key_combo = ttk.Combobox(params_frame, values=KEY_NAMES,
                                      state='readonly', width=30)
        self.key_combo.grid(row=0, column=1, sticky='w', padx=5)
        self.key_combo.current(0)
        self.key_combo.bind('<<ComboboxSelected>>', self.on_key_selected)

        tk.Label(params_frame, text="Размер блока (строк):").grid(row=1, column=0, sticky='w')
        tk.Entry(params_frame, textvariable=self.chunk_size, width=15).grid(row=1, column=1, sticky='w', padx=5)
        tk.Button(params_frame, text="Рассчитать по 10% от файла",
                  command=self.calc_chunk).grid(row=1, column=2, padx=5)

        # ===== ДЕЙСТВИЯ =====
        action_frame = tk.Frame(self.root, pady=10)
        action_frame.pack(fill=tk.X, padx=10)
        tk.Button(action_frame, text="[GEN] Сгенерировать data.csv",
                  command=self.generate_data, bg="lightblue", width=25).pack(side=tk.LEFT, padx=5)
        tk.Button(action_frame, text="[RUN] Сортировать",
                  command=self.start_sort, bg="lightgreen", width=20).pack(side=tk.LEFT, padx=5)
        tk.Button(action_frame, text="[CHECK] Проверить",
                  command=self.check_result, bg="lightyellow", width=18).pack(side=tk.LEFT, padx=5)
        tk.Button(action_frame, text="[HEAD] Показать начало",
                  command=self.show_head, bg="lightyellow", width=18).pack(side=tk.LEFT, padx=5)

        # ===== ПРОГРЕСС =====
        self.progress = ttk.Progressbar(self.root, mode='indeterminate', length=800)
        self.progress.pack(fill=tk.X, padx=10, pady=5)

        # ===== ЛОГ =====
        log_frame = tk.LabelFrame(self.root, text="Журнал", padx=10, pady=5)
        log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        self.log_text = tk.Text(log_frame, height=15, font=('Consolas', 9))
        scrollbar = tk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.config(yscrollcommand=scrollbar.set)
        self.log_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # ===== СТАТУС =====
        status_frame = tk.Frame(self.root, bg="#f0f0f0")
        status_frame.pack(fill=tk.X, padx=10, pady=5)
        self.status_label = tk.Label(status_frame, text="Готов", font=('Arial', 10), bg="#f0f0f0")
        self.status_label.pack(side=tk.LEFT, padx=10)
        self.lib_label = tk.Label(status_frame, text="", font=('Arial', 10, 'bold'),
                                  fg="blue", bg="#f0f0f0")
        self.lib_label.pack(side=tk.RIGHT, padx=10)

    def on_key_selected(self, event):
        self.sort_key.set(self.key_combo.current())

    def log(self, msg):
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)

    def switch_module(self, module_name):
        if self.sort_lib:
            try:
                self.sort_lib.destroy()
            except Exception:
                pass
        base_dir = os.path.dirname(os.path.abspath(__file__))
        try:
            if module_name == "cpp":
                lib_path = os.path.join(base_dir, "external_sort.dll")
                if not os.path.exists(lib_path):
                    raise FileNotFoundError(
                        f"Файл {lib_path} не найден.\n"
                        f"Скомпилируйте: g++ -O2 -shared -static -std=c++17 -o external_sort.dll external_sort.cpp")
                self.sort_lib = CppSortLib(lib_path)
                self.lib_label.config(text="Модуль: C++")
                self.rb_cpp.config(fg="green")
                self.rb_py.config(fg="black")
            else:
                self.sort_lib = PySortLib()
                self.lib_label.config(text="Модуль: Python")
                self.rb_cpp.config(fg="black")
                self.rb_py.config(fg="green")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
            self.current_module.set("python")
            self.switch_module("python")

    def browse_input(self):
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if path:
            self.input_file.set(path)

    def browse_output(self):
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self.output_file.set(path)

    def calc_chunk(self):
        try:
            path = self.input_file.get()
            if not os.path.exists(path):
                messagebox.showwarning("Внимание", "Входной файл не найден")
                return
            file_size = os.path.getsize(path)
            budget_bytes = int(file_size * 0.10)
            bytes_per_record = 450 if self.current_module.get() == "python" else 150
            usable = int(budget_bytes * 0.7)
            chunk = max(10000, usable // bytes_per_record)
            self.chunk_size.set(str(chunk))
            self.log(f"Размер файла: {file_size / (1024**2):.1f} МБ")
            self.log(f"Лимит 10%: {budget_bytes / (1024**2):.1f} МБ")
            self.log(f"Модуль: {self.current_module.get()}, bytes/record ~ {bytes_per_record}")
            self.log(f"chunk_size = {chunk:,} строк (~{chunk * bytes_per_record / (1024**2):.1f} МБ)")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))

    def generate_data(self):
        if self.is_running:
            messagebox.showwarning("Внимание", "Процесс уже выполняется")
            return
        self.is_running = True
        self.progress.start()
        self.status_label.config(text="Генерация...", fg='orange')

        def task():
            try:
                import generator
                self.log("=== Начало генерации data.csv ===")
                generator.generate_csv('data.csv', target_size_gb=1.1)
                self.log("[OK] Генерация завершена")
            except Exception as e:
                self.log(f"[ERROR] Ошибка: {e}")
            finally:
                self.is_running = False
                self.root.after(0, self.progress.stop)
                self.root.after(0, lambda: self.status_label.config(text="Готов", fg='green'))

        threading.Thread(target=task, daemon=True).start()

    def start_sort(self):
        try:
            chunk = int(self.chunk_size.get())
            if chunk < 1000:
                raise ValueError("chunk_size слишком мал")
        except ValueError:
            messagebox.showerror("Ошибка", "chunk_size должен быть числом >= 1000")
            return

        sort_key = self.sort_key.get()
        input_path = self.input_file.get()
        output_path = self.output_file.get()

        if not os.path.exists(input_path):
            messagebox.showerror("Ошибка", f"Входной файл не найден: {input_path}")
            return

        self.is_running = True
        self.progress.start()
        self.status_label.config(text="Сортировка...", fg='orange')

        def task():
            try:
                self.log(f"\n=== Сортировка ({self.lib_label.cget('text')}) ===")
                self.log(f"Ключ: {KEY_NAMES[sort_key]}")
                self.log(f"Chunk size: {chunk:,} строк")
                self.log(f"Вход: {input_path}")
                self.log(f"Выход: {output_path}")

                mem_before = get_memory_mb()
                self.log(f"Память до сортировки: {mem_before:.1f} МБ")

                file_size = os.path.getsize(input_path)
                budget_mb = file_size * 0.10 / (1024 * 1024)
                bytes_per_record = 450 if 'Python' in self.lib_label.cget('text') else 150
                buffer_mb = chunk * bytes_per_record / (1024 * 1024)
                self.log(f"Лимит 10% от файла: {budget_mb:.1f} МБ")
                self.log(f"Оценка буфера: {buffer_mb:.1f} МБ")

                t0 = time.perf_counter()
                m = self.sort_lib.sort(input_path, output_path, sort_key, chunk)
                total_time = time.perf_counter() - t0

                mem_after = get_memory_mb()
                self.log(f"Память после сортировки: {mem_after:.1f} МБ")

                if m['success']:
                    self.log(f"[OK] Успешно!")
                    self.log(f"   Строк прочитано: {m['total_rows']:,}")
                    self.log(f"   Строк записано:  {m['output_rows']:,}")
                    self.log(f"   Временных файлов: {m['temp_files_count']}")
                    self.log(f"   Время разбивки: {m['split_time_ms']/1000:.2f} сек")
                    self.log(f"   Время слияния:  {m['merge_time_ms']/1000:.2f} сек")
                    self.log(f"   Общее время:    {total_time:.2f} сек")
                    if total_time > 600:
                        self.log(f"   [WARN] Превышен лимит 10 минут!")
                    else:
                        self.log(f"   [OK] В пределах лимита 10 минут")
                else:
                    self.log(f"[ERROR] Ошибка: {m.get('error_msg', 'неизвестно')}")
            except Exception as e:
                self.log(f"[ERROR] Исключение: {e}")
            finally:
                self.is_running = False
                self.root.after(0, self.progress.stop)
                self.root.after(0, lambda: self.status_label.config(text="Готов", fg='green'))

        threading.Thread(target=task, daemon=True).start()

    def check_result(self):
        path = self.output_file.get()
        if not os.path.exists(path):
            messagebox.showerror("Ошибка",
                                 f"Выходной файл не найден: {path}\n\n"
                                 f"Сначала выполните сортировку кнопкой '[RUN] Сортировать'.")
            return
        if self.is_running:
            messagebox.showwarning("Внимание", "Дождитесь окончания текущей операции")
            return

        sort_key = self.sort_key.get()
        self.is_running = True
        self.progress.start()
        self.status_label.config(text="Проверка сортировки...", fg='orange')

        def task():
            try:
                self.log(f"\n=== Проверка (ключ: {KEY_NAMES[sort_key]}) ===")
                mem_before = get_memory_mb()
                rows, is_sorted = self.sort_lib.check(path, sort_key)
                mem_after = get_memory_mb()
                self.log(f"Память при проверке: {mem_before:.1f} -> {mem_after:.1f} МБ")
                if is_sorted:
                    self.log(f"[OK] Файл отсортирован. Строк: {rows:,}")
                    self.root.after(0, lambda: messagebox.showinfo(
                        "Проверка", f"Файл отсортирован корректно!\nСтрок: {rows:,}"))
                else:
                    self.log(f"[FAIL] Файл НЕ отсортирован!")
                    self.root.after(0, lambda: messagebox.showerror(
                        "Проверка", "Файл не отсортирован корректно!"))
            except Exception as e:
                self.log(f"[ERROR] {e}")
            finally:
                self.is_running = False
                self.root.after(0, self.progress.stop)
                self.root.after(0, lambda: self.status_label.config(text="Готов", fg='green'))

        threading.Thread(target=task, daemon=True).start()

    def show_head(self):
        path = self.output_file.get()
        if not os.path.exists(path):
            messagebox.showerror("Ошибка",
                                 f"Выходной файл не найден: {path}\n\n"
                                 f"Сначала выполните сортировку кнопкой '[RUN] Сортировать'.")
            return
        if self.is_running:
            messagebox.showwarning("Внимание", "Дождитесь окончания текущей операции")
            return

        self.is_running = True
        self.progress.start()
        self.status_label.config(text="Чтение начала файла...", fg='orange')

        def task():
            try:
                lines = self.sort_lib.head(path, 15)
                self.log("\n=== Начало выходного файла ===")
                for line in lines:
                    self.log(line)
            except Exception as e:
                self.log(f"[ERROR] Ошибка чтения: {e}")
            finally:
                self.is_running = False
                self.root.after(0, self.progress.stop)
                self.root.after(0, lambda: self.status_label.config(text="Готов", fg='green'))

        threading.Thread(target=task, daemon=True).start()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = SortGUI()
    app.run()