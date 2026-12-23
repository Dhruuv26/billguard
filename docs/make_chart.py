"""Chart of the published benchmark (270 held-out synthetic pairs). Numbers are copied from that run's results table."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

CLAUSES = {"flat price": (73.0, 97.3), "tiered": (76.9, 76.9), "volume\ndiscount": (81.3, 83.7), "fee rule": (97.8, 98.7),
           "GST": (100, 100), "SLA": (100, 100)}
RECALL = {"price\nmismatch": (81.5, 96.3), "discount\nmissed": (86.7, 93.3), "discount\nwrong": (65.5, 82.8),
          "unauth.\nfee": (100, 100), "excess\nfee": (100, 100), "duplicate": (100, 100), "arithmetic": (97.3, 97.3),
          "tax": (100, 100), "SLA\ncredit": (100, 100)}

fig, axes = plt.subplots(1, 2, figsize=(13, 4.4), gridspec_kw={"width_ratios": [1, 1.5]})
for ax, data, title in ((axes[0], CLAUSES, "Clause extraction accuracy"), (axes[1], RECALL, "Detection recall by error type")):
    x = range(len(data))
    ax.bar([i - 0.2 for i in x], [v[0] for v in data.values()], 0.4, label="Rules", color="#8a8a85")
    ax.bar([i + 0.2 for i in x], [v[1] for v in data.values()], 0.4, label="Hybrid (qwen2.5:3b + Rules)", color="#1f5a3d")
    ax.set_xticks(list(x), list(data), fontsize=8)
    ax.set_ylim(0, 105)
    ax.set_ylabel("%")
    ax.set_title(title, loc="left", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, ncol=2, loc="lower right", bbox_to_anchor=(1, 1.0))
fig.tight_layout()
fig.savefig(Path(__file__).with_name("evaluation.png"), dpi=160)
