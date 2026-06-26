import pandas as pd
import os
import glob
import sys
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from scripts.aggregate_data import aggregate

input_dir = r"C:\Users\pongs\Desktop\NEW PRO\Data\05"
all_folders = [os.path.join(input_dir, d) for d in os.listdir(input_dir) if os.path.isdir(os.path.join(input_dir, d))]
combined_ohlcv = []

for folder in all_folders:
    # Aggregated file path
    date_str = os.path.basename(folder).replace("SOLUSDT", "").replace(".csv", "")
    temp_output = f"SOLUSDT_15min_{date_str}.csv"
    
    # Path to actual CSV file
    file_path = os.path.join(folder, os.path.basename(folder))
    
    # Aggregate
    aggregate(file_path, temp_output, timeframe='15min')
    
    # Load and append
    df = pd.read_csv(temp_output, index_col=0, parse_dates=True)
    combined_ohlcv.append(df)
    os.remove(temp_output) # Clean up

# Combine all
final_df = pd.concat(combined_ohlcv)
final_df.sort_index(inplace=True)
final_df.to_csv("SOLUSDT_15min_May2026_Full.csv")
print(f"Aggregated and combined {len(combined_ohlcv)} days into SOLUSDT_15min_May2026_Full.csv with {len(final_df)} candles.")
