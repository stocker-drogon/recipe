import tkinter as tk
from tkinter import messagebox, ttk
import base64
import html
import io
import json
import mimetypes
import os
import datetime
import re
import shutil

try:
    from PIL import Image, ImageOps  # Installation: py -m pip install Pillow
except ImportError:
    Image = None  # Ohne Pillow werden Bilder unverkleinert eingebettet

# Die Daten werden ab sofort direkt in die HTML-Datei geschrieben.
HTML_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

# Vor jeder Änderung wird die bisherige index.html hierhin kopiert.
BACKUP_DIR = os.path.join(os.path.dirname(HTML_FILE), "backups")
MAX_BACKUPS = 30

# Neue Bilder werden vor dem Einbetten verkleinert.
MAX_IMAGE_SIZE = 1200  # längste Seite in Pixeln
JPEG_QUALITY = 80

# Symbol für iPhone-Home-Bildschirm und Browser-Tab, wird beim Speichern eingebettet
ICON_FILE = os.path.join(os.path.dirname(HTML_FILE), "mein_icon.png")
ICON_SIZE = 180  # von iOS erwartete Größe in Pixeln

# Platzhalter im Bild-Feld für ein bereits eingebettetes Bild
EMBEDDED_IMAGE = "[Integriertes Bild]"

# Der script-Block mit den Rezept-Daten (Gruppe 2 = JSON)
DATA_PATTERN = re.compile(
    r'(<script id="recipe-data">\s*window\.APP_RECIPES\s*=\s*)(.*?)(;\s*</script>)',
    re.DOTALL
)

def create_backup():
    """Kopiert die aktuelle index.html nach backups/ und behält nur die neuesten Kopien."""
    os.makedirs(BACKUP_DIR, exist_ok=True)

    # Backups nicht zusätzlich in Git aufnehmen
    ignore_file = os.path.join(BACKUP_DIR, ".gitignore")
    if not os.path.exists(ignore_file):
        with open(ignore_file, "w", encoding="utf-8") as f:
            f.write("*\n")

    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    shutil.copy2(HTML_FILE, os.path.join(BACKUP_DIR, f"index_{stamp}.html"))

    backups = sorted(
        n for n in os.listdir(BACKUP_DIR)
        if re.fullmatch(r"index_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.html", n)
    )
    for old in backups[:-MAX_BACKUPS]:
        try:
            os.remove(os.path.join(BACKUP_DIR, old))
        except OSError:
            pass  # Aufräumen darf das Speichern nicht verhindern

def shrink_image(img, max_size):
    """Verkleinert auf max_size Pixel (längste Seite) und ersetzt Transparenz durch Weiß."""
    img = ImageOps.exif_transpose(img)  # Drehung von Handyfotos übernehmen
    img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    img = img.convert("RGBA")
    flat = Image.new("RGB", img.size, "white")
    flat.paste(img, mask=img.getchannel("A"))
    return flat

def embed_app_icon(content):
    """Setzt mein_icon.png als App-Symbol (iPhone) und Browser-Symbol in den HTML-Text ein.
    Ohne Pillow oder ohne die Datei bleiben die vorhandenen Symbole erhalten."""
    if Image is None or not os.path.isfile(ICON_FILE):
        return content
    with Image.open(ICON_FILE) as img:
        buffer = io.BytesIO()
        shrink_image(img, ICON_SIZE).save(buffer, "PNG", optimize=True)  # iOS erwartet PNG
    url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    for start in ('<link rel="apple-touch-icon"', '<link rel="icon" type="image/png"'):
        content = re.sub(re.escape(start) + r'[^>]*>', f'{start} href="{url}" />', content, count=1)
    return content

def image_to_data_url(path):
    """Liest ein Bild, verkleinert es (falls Pillow installiert ist) und gibt eine data:-URL zurück."""
    with open(path, "rb") as f:
        raw = f.read()
    mime_type = mimetypes.guess_type(path)[0] or "image/jpeg"

    if Image is not None:
        with Image.open(io.BytesIO(raw)) as img:
            too_large = max(img.size) > MAX_IMAGE_SIZE
            buffer = io.BytesIO()
            shrink_image(img, MAX_IMAGE_SIZE).save(buffer, "JPEG", quality=JPEG_QUALITY, optimize=True)
        # Kleine Bilder nur ersetzen, wenn sie dadurch wirklich kleiner werden
        if too_large or buffer.tell() < len(raw):
            raw = buffer.getvalue()
            mime_type = "image/jpeg"

    return f"data:{mime_type};base64,{base64.b64encode(raw).decode('ascii')}"

def instructions_to_html(data):
    """Zubereitung für den Druck, gleiche Regeln wie parseInstructions() in index.html:
    normale Zeile = nummerierter Schritt, "- ..." = Unterpunkt des vorherigen Schritts."""
    text = "\n".join(data) if isinstance(data, list) else str(data or "")
    out = ""
    in_ol = in_ul = li_open = False

    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        bullet = re.match(r"[-*]\s+(.+)", line)
        if bullet:
            if not in_ul:
                out += "<ul>"
                in_ul = True
            out += f"<li>{html.escape(bullet.group(1))}</li>"
        else:
            if in_ul:
                out += "</ul>"
                in_ul = False
            if li_open:
                out += "</li>"
            if not in_ol:
                out += "<ol>"
                in_ol = True
            out += f"<li>{html.escape(line)}"
            li_open = True

    if in_ul: out += "</ul>"
    if li_open: out += "</li>"
    if in_ol: out += "</ol>"
    return out

class EditableTreeview(ttk.Treeview):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self._save_edit = None
        self.bind("<Double-1>", self.on_double_click)
        self.bind("<Delete>", self.on_delete)
        
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Zeile davor einfügen", command=self.insert_row)
        self.menu.add_command(label="Zeile löschen", command=self.delete_row)
        self.bind("<Button-3>", self.show_context_menu)

    def show_context_menu(self, event):
        item = self.identify_row(event.y)
        if item:
            self.selection_set(item)
            self.menu.post(event.x_root, event.y_root)

    def insert_row(self):
        sel = self.selection()
        if sel:
            item = sel[0]
            index = self.index(item)
            self.insert("", index, values=("", ""))

    def delete_row(self):
        for item in self.selection():
            if item != self.get_children()[-1]:
                self.delete(item)

    def on_delete(self, event):
        self.delete_row()

    def on_double_click(self, event):
        row_id = self.identify_row(event.y)
        column_id = self.identify_column(event.x)
        if not row_id or not column_id:
            return
        col_index = int(column_id[1:]) - 1
        self.edit_cell(row_id, col_index)

    def commit_edit(self):
        """Übernimmt eine Zelle, die gerade noch bearbeitet wird."""
        if self._save_edit:
            self._save_edit()

    def edit_cell(self, row_id, col_index):
        if not row_id or col_index is None: return
        self.selection_set(row_id)
        self.see(row_id)
        
        column_id = f"#{col_index+1}"
        x, y, width, height = self.bbox(row_id, column_id)
        
        values = list(self.item(row_id, "values"))
        val = values[col_index] if len(values) > col_index else ""

        entry = tk.Entry(self)
        entry.place(x=x, y=y, width=width, height=height)
        entry.insert(0, val)
        entry.focus_set()
        
        def save_edit(e=None):
            if not entry.winfo_exists() or not self.exists(row_id): return
            new_val = entry.get()
            while len(values) <= col_index:
                values.append("")
            values[col_index] = new_val
            self.item(row_id, values=values)
            entry.destroy()
            
            children = self.get_children()
            if row_id == children[-1] and any(str(v).strip() for v in values):
                self.insert("", tk.END, values=("", ""))

        def on_tab(e):
            save_edit()
            next_col = col_index + 1
            next_row = row_id
            children = self.get_children()
            
            if next_col > 1:
                next_col = 0
                idx = children.index(row_id)
                children = self.get_children()
                if idx + 1 < len(children):
                    next_row = children[idx + 1]
                else:
                    next_row = None
            
            if next_row is not None:
                self.after(10, lambda: self.edit_cell(next_row, next_col))
            return "break"

        self._save_edit = save_edit
        entry.bind("<Return>", lambda e: save_edit())
        entry.bind("<FocusOut>", save_edit)
        entry.bind("<Escape>", lambda e: entry.destroy())
        entry.bind("<Tab>", on_tab)

class RecipeManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("🍴 Rezept-Verwaltung am PC")
        self.geometry("950x890")
        
        self.tree_ing: EditableTreeview
        self.text_notes: tk.Text
        
        self.data = {"recipes": [], "last_updated": ""}
        self.recipes = []
        self.current_id = None
        self.load_ok = False  # Speichern ist nur nach erfolgreichem Laden erlaubt
        self.saved_state = None  # Formularinhalt beim letzten Laden/Speichern
        self.icon_warning_shown = False

        self.protocol("WM_DELETE_WINDOW", self.exit_and_save)

        self.load_data()
        self.setup_ui()
        self.refresh_listbox()
        self.clear_form()

    def load_data(self):
        try:
            with open(HTML_FILE, "r", encoding="utf-8") as f:
                content = f.read()

            # Extrahiere das JSON aus dem script-Block
            match = DATA_PATTERN.search(content)
            if not match:
                raise ValueError("Der Datenblock 'recipe-data' wurde nicht gefunden.")
            data = json.loads(match.group(2))
            self.recipes = data["recipes"]
            self.data = data
            self.load_ok = True
        except Exception as e:
            messagebox.showerror(
                "Fehler",
                f"Konnte Daten nicht aus index.html laden:\n{e!r}\n\n"
                "Zum Schutz der vorhandenen Rezepte ist das Speichern gesperrt.\n"
                f"Sicherungskopien liegen, falls vorhanden, in:\n{BACKUP_DIR}"
            )

    def save_data(self, show_msg=True):
        # show_msg steuert nur die Erfolgsmeldung, Fehler werden immer angezeigt.
        if not self.load_ok:
            messagebox.showerror("Fehler", "Speichern ist gesperrt, weil die Rezepte beim Start nicht geladen werden konnten.")
            return False

        try:
            with open(HTML_FILE, "r", encoding="utf-8") as f:
                content = f.read()

            match = DATA_PATTERN.search(content)
            if not match:
                raise ValueError("Der Datenblock 'recipe-data' wurde nicht gefunden.")

            # Ohne Änderung weder Backup anlegen noch schreiben
            old_recipes = None
            try:
                old_recipes = json.loads(match.group(2)).get("recipes")
            except (ValueError, AttributeError):
                pass  # Daten in der Datei sind beschädigt -> neu schreiben

            new_content = content
            if old_recipes != self.recipes:
                self.data["recipes"] = self.recipes
                self.data["last_updated"] = datetime.datetime.now().isoformat()
                json_str = json.dumps(self.data, ensure_ascii=False)

                # Ersetze den alten JSON-String durch den neuen
                new_content = content[:match.start(2)] + json_str + content[match.end(2):]

            try:
                new_content = embed_app_icon(new_content)
            except Exception as e:
                # Ein defektes Symbol darf das Speichern der Rezepte nicht verhindern
                if not self.icon_warning_shown:
                    self.icon_warning_shown = True
                    messagebox.showwarning("Hinweis", f"mein_icon.png konnte nicht verwendet werden, das bisherige Symbol bleibt:\n{e}")

            if new_content != content:
                create_backup()
                with open(HTML_FILE, "w", encoding="utf-8") as f:
                    f.write(new_content)

            if show_msg: messagebox.showinfo("Erfolg", "Alle Rezepte erfolgreich in index.html gespeichert!")
            return True
        except Exception as e:
            messagebox.showerror("Fehler", f"Fehler beim Speichern in index.html:\n{e}")
            return False

    def setup_ui(self):
        # LEFT PANEL: Listbox
        list_frame = tk.Frame(self, width=250, bg="#f0f0f0")
        list_frame.pack(side="left", fill="y", padx=10, pady=10)
        
        tk.Label(list_frame, text="Vorhandene Rezepte", font=("Arial", 12, "bold"), bg="#f0f0f0").pack(pady=5)
        
        self.listbox = tk.Listbox(list_frame, font=("Arial", 11), width=30, exportselection=False)
        self.listbox.pack(side="left", fill="both", expand=True)
        self.listbox.bind("<<ListboxSelect>>", self.on_select)
        
        scroll = tk.Scrollbar(list_frame, command=self.listbox.yview)
        scroll.pack(side="right", fill="y")
        self.listbox.config(yscrollcommand=scroll.set)
        
        # RIGHT PANEL: Form
        form_frame = tk.Frame(self)
        form_frame.pack(side="right", fill="both", expand=True, padx=10, pady=10)

        # Button Frame in Form Frame anstatt List Frame
        btn_frame = tk.Frame(form_frame)
        btn_frame.grid(row=0, column=0, columnspan=2, pady=(0, 10), sticky="w")
        
        tk.Button(btn_frame, text="💾 Speichern", command=self.save_current, bg="#bfdbfe", font=("Arial", 10, "bold")).pack(side="left", padx=5)
        tk.Button(btn_frame, text="+ Neues Rezept", command=self.new_recipe, bg="#dcfce7", font=("Arial", 10, "bold")).pack(side="left", padx=5)
        tk.Button(btn_frame, text="📄 Als PDF drucken", command=self.export_pdf, bg="#e2e8f0", font=("Arial", 10, "bold")).pack(side="left", padx=5)
        tk.Button(btn_frame, text="🗑 Löschen", command=self.delete_current, bg="#fee2e2", font=("Arial", 10, "bold")).pack(side="left", padx=5)
        tk.Button(btn_frame, text="🚪 Beenden", command=self.exit_and_save, bg="#fef08a", font=("Arial", 10, "bold")).pack(side="left", padx=5)
        
        tk.Label(form_frame, text="Rezept-Details", font=("Arial", 16, "bold")).grid(row=1, column=0, columnspan=2, pady=10, sticky="w")
        
        # Grid fields
        tk.Label(form_frame, text="Name:").grid(row=2, column=0, sticky="e", pady=5)
        self.entry_name = tk.Entry(form_frame, width=40, font=("Arial", 11))
        self.entry_name.grid(row=2, column=1, sticky="w", pady=5)
        
        tk.Label(form_frame, text="Kategorien:\n(Komma-getrennt)").grid(row=3, column=0, sticky="e", pady=5)
        cat_frame = tk.Frame(form_frame)
        cat_frame.grid(row=3, column=1, sticky="w", pady=5)
        self.entry_cat = tk.Entry(cat_frame, width=40, font=("Arial", 11))
        self.entry_cat.pack(side="left")
        cat_button = tk.Menubutton(cat_frame, text="Auswählen ▾", relief="raised")
        cat_button.pack(side="left", padx=5)
        self.cat_menu = tk.Menu(cat_button, tearoff=0, postcommand=self.fill_category_menu)
        cat_button.config(menu=self.cat_menu)
        
        tk.Label(form_frame, text="Portionen:").grid(row=4, column=0, sticky="e", pady=5)
        self.entry_port = tk.Entry(form_frame, width=40, font=("Arial", 11))
        self.entry_port.grid(row=4, column=1, sticky="w", pady=5)
        
        tk.Label(form_frame, text="Zeit:").grid(row=5, column=0, sticky="e", pady=5)
        self.entry_time = tk.Entry(form_frame, width=40, font=("Arial", 11))
        self.entry_time.grid(row=5, column=1, sticky="w", pady=5)
        
        tk.Label(form_frame, text="Energie:").grid(row=6, column=0, sticky="e", pady=5)
        self.entry_energy = tk.Entry(form_frame, width=40, font=("Arial", 11))
        self.entry_energy.grid(row=6, column=1, sticky="w", pady=5)
        
        tk.Label(form_frame, text="Quelle (Link):").grid(row=7, column=0, sticky="e", pady=5)
        self.entry_source = tk.Entry(form_frame, width=40, font=("Arial", 11))
        self.entry_source.grid(row=7, column=1, sticky="w", pady=5)
        
        tk.Label(form_frame, text="Bild (URL/Pfad):").grid(row=8, column=0, sticky="e", pady=5)
        img_frame = tk.Frame(form_frame)
        img_frame.grid(row=8, column=1, sticky="w", pady=5)
        self.entry_image = tk.Entry(img_frame, width=30, font=("Arial", 11))
        self.entry_image.pack(side="left")
        tk.Button(img_frame, text="Durchsuchen", command=self.browse_image).pack(side="left", padx=5)
        
        tk.Label(form_frame, text="Zutaten:").grid(row=9, column=0, sticky="ne", pady=10)
        ing_frame = tk.Frame(form_frame)
        ing_frame.grid(row=9, column=1, sticky="w", pady=10)
        
        style = ttk.Style(self)
        style.configure("Treeview.Heading", font=("Arial", 10, "bold"))
        
        cols = ("Amount", "Name")
        self.tree_ing = EditableTreeview(ing_frame, columns=cols, show="headings", height=8)
        self.tree_ing.heading("Amount", text="Menge", anchor="w")
        self.tree_ing.heading("Name", text="Zutat", anchor="w")
        self.tree_ing.column("Amount", width=100)
        self.tree_ing.column("Name", width=250)
        self.tree_ing.pack(side="left", fill="both", expand=True)
        
        ing_scroll = tk.Scrollbar(ing_frame, command=self.tree_ing.yview)
        ing_scroll.pack(side="right", fill="y")
        self.tree_ing.config(yscrollcommand=ing_scroll.set)
        
        tk.Label(form_frame, text="Hinweis: Doppelklick in Zelle zum Bearbeiten.\nRechtsklick um eine neue Zeile dazwischen einzufügen.\nEntf-Taste löscht Zeile.", fg="gray", font=("Arial", 9), justify="left").grid(row=10, column=1, sticky="w", pady=(0, 10))
        
        tk.Label(form_frame, text="Anleitung:\n(1. Schritt, - Sub-Punkt)").grid(row=11, column=0, sticky="ne", pady=10)
        self.text_inst = tk.Text(form_frame, width=50, height=10, font=("Arial", 10))
        self.text_inst.grid(row=11, column=1, sticky="w", pady=10)

        tk.Label(form_frame, text="Anmerkungen:").grid(row=12, column=0, sticky="ne", pady=10)
        self.text_notes = tk.Text(form_frame, width=50, height=4, font=("Arial", 10))
        self.text_notes.grid(row=12, column=1, sticky="w", pady=10)
        
    def browse_image(self):
        from tkinter import filedialog
        filepath = filedialog.askopenfilename(filetypes=[("Bilder", "*.png;*.jpg;*.jpeg;*.gif;*.webp")])
        if filepath:
            self.entry_image.delete(0, tk.END)
            self.entry_image.insert(0, filepath)

    def entered_categories(self):
        return [c.strip() for c in self.entry_cat.get().split(",") if c.strip()]

    def known_categories(self):
        """Alle Kategorien alphabetisch; bei "Schnell"/"schnell" zählt die häufigere Schreibweise."""
        spellings = {}
        for r in self.recipes:
            for c in r.get("categories", []):
                counts = spellings.setdefault(c.lower(), {})
                counts[c] = counts.get(c, 0) + 1
        return [max(counts, key=counts.get) for _, counts in sorted(spellings.items())]

    def fill_category_menu(self):
        self.cat_menu.delete(0, tk.END)
        entered = {c.lower() for c in self.entered_categories()}
        self.cat_vars = []  # Referenzen behalten, sonst verschwinden die Häkchen
        for cat in self.known_categories():
            var = tk.BooleanVar(self, value=cat.lower() in entered)
            self.cat_vars.append(var)
            self.cat_menu.add_checkbutton(label=cat, variable=var, command=lambda c=cat: self.toggle_category(c))

    def toggle_category(self, cat):
        cats = self.entered_categories()
        remaining = [c for c in cats if c.lower() != cat.lower()]
        if len(remaining) == len(cats):
            remaining.append(cat)
        self.entry_cat.delete(0, tk.END)
        self.entry_cat.insert(0, ", ".join(remaining))

    def refresh_listbox(self):
        self.recipes.sort(key=lambda r: r['name'].lower())
        self.listbox.delete(0, tk.END)
        for r in self.recipes:
            self.listbox.insert(tk.END, r["name"])
        self.mark_current_in_list()

    def mark_current_in_list(self):
        self.listbox.selection_clear(0, tk.END)
        for i, r in enumerate(self.recipes):
            if r["id"] == self.current_id:
                self.listbox.selection_set(i)
                self.listbox.see(i)
                break

    def form_state(self):
        """Aktueller Formularinhalt, zum Erkennen ungespeicherter Änderungen."""
        self.tree_ing.commit_edit()
        entries = (self.entry_name, self.entry_cat, self.entry_port, self.entry_time,
                   self.entry_energy, self.entry_source, self.entry_image)
        rows = [tuple(str(v) for v in self.tree_ing.item(item, "values"))
                for item in self.tree_ing.get_children()]
        return (
            [e.get() for e in entries],
            [row for row in rows if any(v.strip() for v in row)],
            [t.get("1.0", "end-1c") for t in (self.text_inst, self.text_notes)],
        )

    def has_unsaved_changes(self):
        return self.form_state() != self.saved_state

    def save_before_leave(self):
        """Speichert offene Änderungen automatisch. False = beim aktuellen Rezept bleiben."""
        if not self.has_unsaved_changes():
            return True
        if not self.entry_name.get().strip():
            # Ohne Namen ist kein Speichern möglich, daher hier als einziger Fall nachfragen
            return messagebox.askyesno("Kein Name", "Das Rezept hat keinen Namen und kann nicht gespeichert werden.\nEingaben verwerfen?")
        return self.save_current(show_msg=False)

    def new_recipe(self):
        if self.save_before_leave():
            self.clear_form()

    def clear_form(self):
        self.current_id = None
        self.listbox.selection_clear(0, tk.END)
        self.entry_name.delete(0, tk.END)
        self.entry_cat.delete(0, tk.END)
        self.entry_port.delete(0, tk.END)
        self.entry_time.delete(0, tk.END)
        self.entry_energy.delete(0, tk.END)
        self.entry_source.delete(0, tk.END)
        self.entry_image.delete(0, tk.END)
        for item in self.tree_ing.get_children():
            self.tree_ing.delete(item)
        self.tree_ing.insert("", tk.END, values=("", ""))
        self.text_inst.delete("1.0", tk.END)
        self.text_notes.delete("1.0", tk.END)
        self.saved_state = self.form_state()

    def on_select(self, event):
        sel = self.listbox.curselection()
        if not sel: return
        # Das Rezept merken, nicht die Position: Speichern kann die Liste umsortieren
        recipe = self.recipes[sel[0]]
        if recipe["id"] == self.current_id: return
        if not self.save_before_leave():
            self.mark_current_in_list()
            return
        self.current_id = recipe["id"]
        self.mark_current_in_list()

        self.entry_name.delete(0, tk.END)
        self.entry_name.insert(0, recipe.get("name", ""))
        
        self.entry_cat.delete(0, tk.END)
        self.entry_cat.insert(0, ", ".join(recipe.get("categories", [])))
        
        self.entry_port.delete(0, tk.END)
        self.entry_port.insert(0, recipe.get("portions", ""))
        
        self.entry_time.delete(0, tk.END)
        self.entry_time.insert(0, recipe.get("prep_time", ""))
        
        self.entry_energy.delete(0, tk.END)
        self.entry_energy.insert(0, recipe.get("energy", ""))
        
        self.entry_source.delete(0, tk.END)
        self.entry_source.insert(0, recipe.get("source", ""))
        
        self.entry_image.delete(0, tk.END)
        img_val = recipe.get("image", "")
        if img_val.startswith("data:image"):
            self.entry_image.insert(0, EMBEDDED_IMAGE)
        else:
            self.entry_image.insert(0, img_val)
        
        # Format ingredients
        ings = recipe.get("ingredients", [])
        for item in self.tree_ing.get_children():
            self.tree_ing.delete(item)
        for ing in ings:
            self.tree_ing.insert("", tk.END, values=(ing.get("amount", ""), ing.get("name", "")))
        self.tree_ing.insert("", tk.END, values=("", ""))
        
        self.text_inst.delete("1.0", tk.END)
        inst_data = recipe.get("instructions", "")
        if isinstance(inst_data, list):
            self.text_inst.insert(tk.END, "\n".join(inst_data))
        else:
            self.text_inst.insert(tk.END, str(inst_data))

        self.text_notes.delete("1.0", tk.END)
        self.text_notes.insert(tk.END, recipe.get("notes", ""))
        self.saved_state = self.form_state()

    def save_current(self, show_msg=True):
        self.tree_ing.commit_edit()
        name = self.entry_name.get().strip()
        if not name:
            messagebox.showwarning("Achtung", "Ein Rezept braucht mindestens einen Namen!")
            return False
            
        # Parse ingredients
        ingredients = []
        for item in self.tree_ing.get_children():
            values = self.tree_ing.item(item, "values")
            amt = str(values[0]).strip() if len(values) > 0 else ""
            nme = str(values[1]).strip() if len(values) > 1 else ""
            if amt or nme:
                ingredients.append({"amount": amt, "name": nme})
                
        # Parse categories
        cats = self.entered_categories()

        # Anleitung als String speichern (Einrückung für Sub-Punkte bleibt erhalten)
        inst_text = self.text_inst.get("1.0", tk.END).strip()

        image_val = self.entry_image.get().strip()
        if os.path.isfile(image_val):
            try:
                image_val = image_to_data_url(image_val)
            except Exception as e:
                messagebox.showerror("Fehler", f"Fehler beim Laden des Bildes:\n{e}")
                return False
            if Image is None:
                messagebox.showwarning("Hinweis", "Das Bild wird unverkleinert eingebettet, weil Pillow fehlt.\nInstallation: py -m pip install Pillow")
        elif image_val == EMBEDDED_IMAGE:
            if self.current_id is not None:
                for r in self.recipes:
                    if r["id"] == self.current_id:
                        image_val = r.get("image", "")
                        break

        recipe_data = {
            "name": name,
            "categories": cats,
            "portions": self.entry_port.get().strip(),
            "prep_time": self.entry_time.get().strip(),
            "energy": self.entry_energy.get().strip(),
            "source": self.entry_source.get().strip(),
            "image": image_val,
            "ingredients": ingredients,
            "instructions": inst_text,
            "notes": self.text_notes.get("1.0", tk.END).strip()
        }

        if self.current_id is None:
            # Create New
            new_id = max([r["id"] for r in self.recipes] + [0]) + 1
            recipe_data["id"] = new_id
            self.recipes.append(recipe_data)
            self.current_id = new_id
        else:
            # Update Existing
            for r in self.recipes:
                if r["id"] == self.current_id:
                    recipe_data["id"] = self.current_id
                    r.update(recipe_data)
                    break
        
        self.refresh_listbox()
        # Ein neu gewähltes Bild ist jetzt eingebettet, die Datei wird nicht mehr gebraucht
        if image_val.startswith("data:image"):
            self.entry_image.delete(0, tk.END)
            self.entry_image.insert(0, EMBEDDED_IMAGE)
        if not self.save_data(show_msg=show_msg):
            self.saved_state = None  # gilt weiter als ungespeichert
            return False
        self.saved_state = self.form_state()
        return True

    def exit_and_save(self):
        # Wird vom Button "Beenden" und vom X des Fensters aufgerufen
        if self.has_unsaved_changes() and not self.entry_name.get().strip():
            if not messagebox.askyesno("Beenden", "Das Rezept hat keinen Namen und kann nicht gespeichert werden.\nTrotzdem beenden und die Eingaben verwerfen?"):
                return
        else:
            if self.has_unsaved_changes():
                saved = self.save_current(show_msg=False)
            else:
                # Schreibt nur, falls ein früheres Speichern (z.B. nach dem Löschen) fehlschlug
                saved = not self.load_ok or self.save_data(show_msg=False)
            if not saved and not messagebox.askyesno("Beenden", "Es konnte nicht gespeichert werden. Trotzdem beenden?"):
                return
        self.destroy()
        
    def delete_current(self):
        if self.current_id is None: return
        if messagebox.askyesno("Löschen", "Soll dieses Rezept wirklich gelöscht werden?"):
            self.recipes = [r for r in self.recipes if r["id"] != self.current_id]
            self.clear_form()
            self.refresh_listbox()
            self.save_data()

    def export_pdf(self):
        if self.current_id is None:
            messagebox.showinfo("Info", "Bitte zuerst ein Rezept auswählen!")
            return
            
        recipe = next((r for r in self.recipes if r["id"] == self.current_id), None)
        if not recipe: return
        
        import tempfile
        import webbrowser
        
        html_content = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{recipe.get('name', 'Rezept')}</title>
<style>
    @media print {{
        @page {{ margin: 0; }} /* Versteckt automatisch die Kopf-/Fußzeilen des Browsers */
        body {{ padding: 1.5cm 1.5cm !important; margin: 0 !important; box-sizing: border-box; }} /* Ersatz für den Druck-Rand */
    }}
    body {{ font-family: Arial, sans-serif; padding: 20px; color: #333; line-height: 1.4; max-width: 800px; margin: 0 auto; }}
    h1 {{ color: #f97316; border-bottom: 2px solid #f97316; padding-bottom: 5px; margin-top: 0; margin-bottom: 15px; font-size: 24px; }}
    h2 {{ color: #f97316; margin-top: 20px; border-bottom: 1px solid #eee; padding-bottom: 3px; margin-bottom: 10px; font-size: 18px; }}
    .meta-info {{ display: flex; flex-wrap: wrap; gap: 15px; margin-bottom: 15px; background: #f9fafb; padding: 10px 15px; border-radius: 6px; border: 1px solid #e5e7eb; }}
    .meta-item {{ font-size: 13px; }}
    .meta-item strong {{ color: #4b5563; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 5px; font-size: 13px; line-height: 1.2; }}
    th, td {{ padding: 2px 5px; text-align: left; border-bottom: 1px solid #e5e7eb; }}
    th {{ background-color: #f9fafb; color: #4b5563; font-weight: 600; padding: 4px 5px; }}
    ol {{ padding-left: 20px; margin-top: 5px; font-size: 14px; }}
    li {{ margin-bottom: 6px; }}
    ul {{ padding-left: 20px; margin-top: 4px; font-size: 14px; }}
    ul li {{ margin-bottom: 3px; }}
    .notes {{ background: #fffbeb; padding: 10px 15px; border-left: 4px solid #fbbf24; margin-top: 5px; white-space: pre-wrap; font-size: 13px; }}
</style>
</head>
<body onload="window.print()">
    <h1>{recipe.get('name', 'Rezept')}</h1>
    <div class="meta-info">"""
        
        if recipe.get('categories'):
            html_content += f'<div class="meta-item"><strong>Kategorien:</strong> {", ".join(recipe.get("categories", []))}</div>'
        if recipe.get('portions'):
            html_content += f'<div class="meta-item"><strong>Portionen:</strong> {recipe.get("portions", "")}</div>'
        if recipe.get('prep_time'):
            html_content += f'<div class="meta-item"><strong>Zeit:</strong> {recipe.get("prep_time", "")}</div>'
        if recipe.get('energy'):
            html_content += f'<div class="meta-item"><strong>Energie:</strong> {recipe.get("energy", "")}</div>'
            
        html_content += """</div>
    
    <h2>Zutaten</h2>
    <table>
        <tr><th style="width: 30%;">Menge</th><th>Zutat</th></tr>"""
        
        for ing in recipe.get('ingredients', []):
            html_content += f"<tr><td>{ing.get('amount','')}</td><td>{ing.get('name','')}</td></tr>"
            
        html_content += """
    </table>
    
    <h2>Zubereitung</h2>
    """
        html_content += instructions_to_html(recipe.get('instructions', ''))

        if recipe.get('notes'):
            html_content += f"""
    <h2>Anmerkungen</h2>
    <div class="notes">{recipe.get('notes', '')}</div>"""
        
        if recipe.get('source'):
            html_content += f"""<p style="margin-top: 15px; font-size: 12px; color: #9ca3af;">Quelle: {recipe.get('source', '')}</p>"""

        html_content += """
</body>
</html>"""
        
        fd, path = tempfile.mkstemp(suffix=".html")
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(html_content)
        webbrowser.open('file://' + os.path.realpath(path))

if __name__ == "__main__":
    app = RecipeManagerApp()
    app.mainloop()
