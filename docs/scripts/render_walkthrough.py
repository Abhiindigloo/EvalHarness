import re, sys
from pathlib import Path
out = Path(sys.argv[1]); tmpl = Path(sys.argv[2]).read_text()
def demote(s): return re.sub(r"^(#{1,4}) ", lambda m: "#" * min(len(m.group(1)) + 2, 6) + " ", s, flags=re.M)
def rep(m):
    kind, rest = m.group(1), m.group(2)
    if kind == "file":
        s = (out / rest).read_text().rstrip("\n")
    elif kind == "head":
        f, n = rest.rsplit(":", 1); s = "\n".join((out / f).read_text().splitlines()[: int(n)]).rstrip()
    elif kind == "tail":
        f, n = rest.rsplit(":", 1); s = "\n".join((out / f).read_text().rstrip("\n").splitlines()[-int(n):])
    else:  # between:file:start:end
        f, a, b = rest.split(":", 2); txt = (out / f).read_text()
        s = txt[txt.index(a): txt.index(b)].rstrip()
    return s if rest.endswith(".txt") or ".txt:" in rest else demote(s)
print(re.sub(r"\{\{(file|head|tail|between):([^}]+)\}\}", rep, tmpl))
