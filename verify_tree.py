"""Structural guard: run before every push.  python3 verify_tree.py"""
import ast, json, os, sys

APP = "alphax_invoice_capture"
ROOT = os.path.dirname(os.path.abspath(__file__))
P = lambda *a: os.path.join(ROOT, APP, *a)
errors = []

REQUIRED = ["__init__.py", "hooks.py", "modules.txt", "patches.txt", "install.py", "engine.py", "api.py",
            "parser/__init__.py", "parser/zatca_text.py", "public/images/logo.svg", "translations/ar.csv",
            "alphax_invoice_capture/__init__.py", "alphax_invoice_capture/doctype/__init__.py",
            "patches/__init__.py", "patches/v1_1/__init__.py", "patches/v1_1/set_rule_document.py", "intake.py", "targets.py",
            "patches/v2_0/__init__.py", "patches/v2_0/set_target_fields.py",
            "alphax_invoice_capture/report/invoice_capture_review/invoice_capture_review.json",
            "alphax_invoice_capture/report/invoice_capture_review/invoice_capture_review.py"]
for f in REQUIRED:
    if not os.path.exists(P(f)):
        errors.append(f"missing {f}")

dt_root = P("alphax_invoice_capture", "doctype")
names = set()
for slug in sorted(os.listdir(dt_root)):
    d = os.path.join(dt_root, slug)
    if not os.path.isdir(d) or slug.startswith("__"):
        continue
    for need in ("__init__.py", f"{slug}.json", f"{slug}.py"):
        if not os.path.exists(os.path.join(d, need)):
            errors.append(f"{slug}: missing {need}")
    meta = json.load(open(os.path.join(d, f"{slug}.json")))
    names.add(meta["name"])
    if meta["name"].lower().replace(" ", "_") != slug:
        errors.append(f"{slug}: name mismatch {meta['name']}")
    if meta["module"] != "AlphaX Invoice Capture":
        errors.append(f"{slug}: wrong module")
    fns = [x["fieldname"] for x in meta["fields"]]
    if len(fns) != len(set(fns)):
        errors.append(f"{slug}: duplicate fieldnames")
    if meta["field_order"] != fns:
        errors.append(f"{slug}: field_order mismatch")
    cls = "".join(w.capitalize() for w in slug.split("_"))
    if f"class {cls}(" not in open(os.path.join(d, f"{slug}.py")).read():
        errors.append(f"{slug}: controller class {cls} missing")

for slug in os.listdir(dt_root):
    j = os.path.join(dt_root, slug, f"{slug}.json")
    if os.path.exists(j):
        for fld in json.load(open(j))["fields"]:
            if fld["fieldtype"] in ("Table",) and fld["options"] not in names:
                errors.append(f"{slug}.{fld['fieldname']}: child {fld['options']} not in app")

for dirpath, _, files in os.walk(P()):
    for fn in files:
        if fn.endswith(".py"):
            try:
                ast.parse(open(os.path.join(dirpath, fn)).read())
            except SyntaxError as e:
                errors.append(f"syntax {fn}: {e}")

hooks = open(P("hooks.py")).read()
for dotted in ("alphax_invoice_capture.install.after_install", "alphax_invoice_capture.install.after_migrate",
               "alphax_invoice_capture.engine.on_target_cancel",
               "alphax_invoice_capture.engine.on_payment_entry_cancel"):
    if dotted not in hooks:
        errors.append(f"hooks missing {dotted}")
    mod, fn = dotted.rsplit(".", 1)
    if f"def {fn}(" not in open(P(*mod.split(".")[1:]) + ".py").read():
        errors.append(f"{dotted} not defined")

for line in open(P("patches.txt")).read().split():
    if line.startswith("alphax_invoice_capture."):
        if not os.path.exists(P(*line.split(".")[1:]) + ".py"):
            errors.append(f"patch module missing: {line}")
rule = json.load(open(os.path.join(dt_root, "invoice_account_rule", "invoice_account_rule.json")))
doc_f = next((x for x in rule["fields"] if x["fieldname"] == "document"), None)
if not doc_f or not doc_f.get("reqd") or doc_f.get("options") != "Journal Entry\nPayment Entry\nParty Account\nItem":
    errors.append("Invoice Account Rule.document must be required with Journal Entry / Payment Entry / Party Account")

print("\n".join(errors) if errors else "verify_tree: OK")
sys.exit(1 if errors else 0)
