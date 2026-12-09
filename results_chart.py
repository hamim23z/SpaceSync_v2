import pandas as pd
import matplotlib.pyplot as plt

rows = [
    ("Random", [6.30]), ("Rules: cheapest", [7.75]), ("Rules: style", [7.93]),
    ("Single PPO",[7.32, 7.27]), ("IPPO", [8.04, 8.27]), ("MAPPO", [8.07, 8.25])
    ]

colors = ["#9e9e9e", "#4c78a8", "#72b7b2", "#f58518", "#54a24b", "#b279a2"]

df = pd.DataFrame({"method": [r[0] for r in rows], "runs": [r[1] for r in rows]})
df["mean"] = df["runs"].apply(lambda v: sum(v) / len(v))

fig, ax = plt.subplots(figsize=(8, 4.8))
ax.bar(df["method"], df["mean"], color=colors, edgecolor="black")
for i, runs in enumerate(df["runs"]):
    ax.scatter([i] * len(runs), runs, color="black", zorder=3, s=25)
for i, m in enumerate(df["mean"]):
    ax.text(i, m + 0.12, f"{m:.2f}", ha="center")
ax.set_ylabel("Average return on unseen items")
ax.set_title("Three agents score highest on unseen items")
ax.set_ylim(0, 9)
plt.xticks(rotation=20)
fig.text(0.5, 0.01, "The bars show the mean and the dots show each training seed.", ha="center", fontsize=9)
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig("return_by_method.png", dpi=200)