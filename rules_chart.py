import pandas as pd
import matplotlib.pyplot as plt

rows = [
    ("Random", [51.2], [55.7]), ("Single PPO", [12.0, 16.0], [32.4, 44.0]),
    ("IPPO", [1.9, 0.0], [10.6, 4.9]), ("MAPPO", [0.5, 0.1], [10.9, 10.7])
]

colors = ["#9e9e9e", "#f58518", "#54a24b", "#b279a2"]
df = pd.DataFrame(rows, columns=["method", "swapped", "moved"])

fig, axes = plt.subplots(1, 2, figsize=(10, 4.6), sharey=True)
for ax, col, title in zip(axes, ["swapped", "moved"], ["Item had to be swapped", "Spot had to be moved"]):
    means = df[col].apply(lambda v: sum(v) / len(v))
    ax.bar(df["method"], means, color=colors, edgecolor="black")
    for i, runs in enumerate(df[col]):
        ax.scatter([i] * len(runs), runs, color="black", s=22, zorder=3)
        ax.text(i, max(runs) + 1.5, f"{sum(runs) / len(runs):.1f}%", ha="center")
    
    ax.set_title(title)
    ax.set_ylim(0, 68)
axes[0].set_ylabel("Share of rounds (%)")
fig.suptitle("How often each method broke the room's rules")
fig.tight_layout(rect=(0, 0.04, 1, 0.95))
fig.savefig("why_single_does_bad.png", dpi=200)