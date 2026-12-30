"""The version in the address of a page plugin's main file: the snapshot's `main` is "main.js?v=<tag>".

The page announces every plugin's main file by <link rel="modulepreload"> (ext.js, loadExtensions). After a reload Safari
runs a file announced so from its memory, without asking the hub: a plugin updated in place, the core's own ones too, ran
its old main file next to its new other files. The tag is that of the file itself: a changed file is another address. The
files it imports ("./lib.js") drop the query, keep their addresses and are asked about on every reload, as before.
A file of its own for the reason of core/pluginstyle.py."""
import os


def stamped(folder, main):
    """main with the tag of its file in the folder; as it is, when there is no such file."""
    try:
        st = os.stat(os.path.join(folder, main))
    except (OSError, TypeError, ValueError):
        return main
    return f"{main}?v={st.st_mtime_ns:x}-{st.st_size:x}"
