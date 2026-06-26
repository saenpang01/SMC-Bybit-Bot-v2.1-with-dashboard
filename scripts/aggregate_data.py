import pandas as pd
import argparse
import os

def aggregate(input_path, output_path, timeframe='15T'):
    # Load trade data
    df = pd.read_csv(input_path)
    # Correctly parse Unix timestamp (seconds)
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='s')
    df.set_index('timestamp', inplace=True)
    
    # Aggregate to OHLCV
    ohlcv = df['price'].resample(timeframe).ohlc()
    ohlcv['volume'] = df['size'].resample(timeframe).sum()
    ohlcv.dropna(inplace=True)
    
    # Save
    ohlcv.to_csv(output_path)
    print(f"Aggregated {len(ohlcv)} candles to {output_path}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--tf", default="15T")
    args = parser.parse_args()
    
    aggregate(args.input, args.output, args.tf)
