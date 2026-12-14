import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk


SCRIPTS = Path(__file__).resolve().parent
DECRYPTORS = {'.cia': 'decrypt_cia.py', '.3ds': 'decrypt_3ds.py'}


def output_path(source, destination):
    return destination / f'{source.stem}-decrypted{source.suffix.lower()}'


def decrypt_file(source, destination, log):
    """Run the existing decryptor on a private copy and publish its output."""
    suffix = source.suffix.lower()
    if suffix not in DECRYPTORS or not source.is_file():
        raise ValueError('Choose an existing .cia or .3ds file.')
    if not destination.is_dir():
        raise ValueError('Choose an existing output folder.')
    if suffix == '.3ds':
        with source.open('rb') as rom:
            rom.seek(0x100)
            if rom.read(4) != b'NCSD':
                raise ValueError('This file has no NCSD header. Choose a valid .3ds file.')

    result = output_path(source, destination)
    if result.exists() or result.is_symlink():
        raise FileExistsError(f'{result.name} already exists. Choose another output folder.')

    with tempfile.TemporaryDirectory(prefix='.3ds-decrypt-', dir=destination) as temp_dir:
        staged_input = Path(temp_dir) / f'{source.stem}{suffix}'
        log(f'Preparing {source.name}…\n')
        shutil.copyfile(source, staged_input)
        log('Decrypting…\n')
        command = [sys.executable, '-u', str(SCRIPTS / DECRYPTORS[suffix]), str(staged_input)]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding='utf-8', errors='replace') as process:
            for line in process.stdout:
                log(line.replace(str(temp_dir) + os.sep, ''))
            status = process.wait()
        if status:
            raise RuntimeError(f'The decryptor exited with status {status}. See the activity log.')

        staged_result = output_path(staged_input, staged_input.parent) if suffix == '.cia' else staged_input
        if not staged_result.is_file() or staged_result.stat().st_size != source.stat().st_size:
            raise RuntimeError('The decryptor did not produce a complete output file.')

        try:
            os.link(staged_result, result)
        except FileExistsError:
            raise FileExistsError(f'{result.name} already exists. Choose another output folder.') from None
    return result


class DecryptApp:
    def __init__(self, root):
        self.root = root
        self.source = tk.StringVar()
        self.destination = tk.StringVar()
        self.status = tk.StringVar(value='Choose a file to begin.')
        self.events = queue.Queue()
        self.busy = False
        self.result = None

        root.title('3DS Decrypt')
        root.geometry('690x510')
        root.minsize(510, 420)
        root.protocol('WM_DELETE_WINDOW', self.close)

        panel = ttk.Frame(root, padding=24)
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(7, weight=1)

        ttk.Label(panel, text='3DS Decrypt', font=('TkDefaultFont', 24, 'bold')).grid(row=0, sticky='w')
        ttk.Label(panel, text='Decrypt a CIA or 3DS file and save a separate copy.').grid(
            row=1, sticky='w', pady=(2, 18))

        self.source_button = self.path_field(panel, 2, 'Source file', self.source, self.choose_source)
        self.folder_button = self.path_field(panel, 3, 'Output folder', self.destination, self.choose_folder)

        actions = ttk.Frame(panel)
        actions.grid(row=4, sticky='ew', pady=(4, 0))
        self.decrypt_button = ttk.Button(actions, text='Decrypt', command=self.start, state='disabled')
        self.decrypt_button.pack(side='left')
        self.reveal_button = ttk.Button(actions, text='Show output in Finder', command=self.reveal, state='disabled')
        if sys.platform == 'darwin':
            self.reveal_button.pack(side='left', padx=(8, 0))

        self.progress = ttk.Progressbar(panel, mode='indeterminate')
        self.progress.grid(row=5, sticky='ew', pady=(12, 4))
        ttk.Label(panel, textvariable=self.status, wraplength=460).grid(row=6, sticky='w', pady=(0, 8))

        log_panel = ttk.LabelFrame(panel, text='Activity', padding=6)
        log_panel.grid(row=7, sticky='nsew')
        self.log = tk.Text(log_panel, wrap='word', state='disabled', font='TkFixedFont', height=6)
        scroll = ttk.Scrollbar(log_panel, orient='vertical', command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.log.pack(side='left', fill='both', expand=True)

    def path_field(self, panel, row, label, variable, command):
        field = ttk.Frame(panel)
        field.grid(row=row, sticky='ew', pady=(0, 12))
        field.columnconfigure(0, weight=1)
        ttk.Label(field, text=label).grid(row=0, column=0, columnspan=2, sticky='w')
        ttk.Entry(field, textvariable=variable, state='readonly').grid(row=1, column=0, sticky='ew')
        button = ttk.Button(field, text='Choose…', command=command)
        button.grid(row=1, column=1, padx=(8, 0))
        return button

    def choose_source(self):
        initial_dir = Path(self.source.get()).parent if self.source.get() else Path.home() / 'Downloads'
        selected = filedialog.askopenfilename(
            parent=self.root, title='Choose a CIA or 3DS file', initialdir=str(initial_dir),
            filetypes=[('3DS files', ('*.cia', '*.3ds')), ('All files', '*')])
        if selected:
            self.source.set(selected)
            if not self.destination.get():
                self.destination.set(str(Path(selected).parent))
            self.refresh_selection()

    def choose_folder(self):
        selected = filedialog.askdirectory(
            parent=self.root, title='Choose an output folder', mustexist=True,
            initialdir=self.destination.get() or str(Path.home()))
        if selected:
            self.destination.set(selected)
            self.refresh_selection()

    def refresh_selection(self):
        self.result = None
        self.reveal_button.configure(state='disabled')
        source = Path(self.source.get())
        valid = source.is_file() and source.suffix.lower() in DECRYPTORS and bool(self.destination.get())
        self.decrypt_button.configure(state='normal' if valid else 'disabled')
        if valid:
            self.status.set(f'Output: {output_path(source, Path(self.destination.get())).name}')
        elif self.source.get():
            self.status.set('Choose a .cia or .3ds file.')

    def start(self):
        source = Path(self.source.get())
        destination = Path(self.destination.get())
        self.busy = True
        self.result = None
        for button in (self.source_button, self.folder_button, self.decrypt_button, self.reveal_button):
            button.configure(state='disabled')
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')
        self.status.set('Decrypting…')
        self.progress.start()
        threading.Thread(target=self.run_decryption, args=(source, destination)).start()
        self.root.after(60, self.read_events)

    def run_decryption(self, source, destination):
        try:
            result = decrypt_file(source, destination, lambda line: self.events.put(('log', line)))
        except (OSError, RuntimeError, ValueError) as error:
            self.events.put(('error', str(error)))
        else:
            self.events.put(('done', result))

    def read_events(self):
        lines = []
        for _ in range(250):
            try:
                event, value = self.events.get_nowait()
            except queue.Empty:
                break
            if event == 'log':
                lines.append(value)
                continue
            self.busy = False
            self.progress.stop()
            for button in (self.source_button, self.folder_button, self.decrypt_button):
                button.configure(state='normal')
            if event == 'done':
                self.result = value
                self.reveal_button.configure(state='normal')
                self.status.set(f'Saved {value.name}')
                lines.append(f'\nSaved to {value}\n')
            else:
                self.status.set(value)
                lines.append(f'\n{value}\n')
        if lines:
            self.log.configure(state='normal')
            self.log.insert('end', ''.join(lines))
            self.log.see('end')
            self.log.configure(state='disabled')
        if self.busy:
            self.root.after(60, self.read_events)

    def reveal(self):
        if self.result is not None:
            subprocess.Popen(['open', '-R', str(self.result)])

    def close(self):
        if self.busy:
            self.status.set('Decryption is running. You can close this window when it finishes.')
        else:
            self.root.destroy()


if __name__ == '__main__':
    window = tk.Tk()
    DecryptApp(window)
    window.mainloop()
