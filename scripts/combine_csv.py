import pandas as pd
import glob
import os

# Combine all SOLUSDT_15m_2026-05-*.csv files
all_files = glob.glob("SOLUSDT_15m_2026-05-*.csv")
li = []

for filename in all_files:
    df = pd.read_csv(filename, index_col=0, parse_dates=True)
    li.append(df)

frame = pd.concat(li, axis=0)
frame.sort_index(inplace=True)
frame.to_csv("SOLUSDT_15m_May2026.csv")
print(f"Combined {len(all_files)} files into SOLUSDT_15m_May2026.csv with {len(frame)} candles.")
