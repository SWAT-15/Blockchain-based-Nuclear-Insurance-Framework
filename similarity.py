import pandas as pd

def compare_csvs(file1_path, file2_path):
    print(f"Comparing: '{file1_path}' AND '{file2_path}'\n" + "-"*50)
    
    # Load the files
    try:
        df1 = pd.read_csv(file1_path)
        df2 = pd.read_csv(file2_path)
    except FileNotFoundError as e:
        print(f"Error loading files: {e}")
        return

    # 1. Check Row Counts
    print(f"[1] Row Counts:")
    print(f"    File 1 ({file1_path}): {len(df1)} rows")
    print(f"    File 2 ({file2_path}): {len(df2)} rows\n")

    # 2. Check Column Alignment
    cols1 = set(df1.columns)
    cols2 = set(df2.columns)
    
    missing_in_1 = cols2 - cols1
    missing_in_2 = cols1 - cols2
    
    print(f"[2] Sensor (Column) Match:")
    if not missing_in_1 and not missing_in_2:
        print("    ✅ SUCCESS: Both files have the exact same columns!")
        print(f"    Total shared columns: {len(cols1)}")
    else:
        print("    ❌ WARNING: Column mismatch detected!")
        if missing_in_1:
            print(f"    Sensors in File 2 but missing in File 1: {missing_in_1}")
        if missing_in_2:
            print(f"    Sensors in File 1 but missing in File 2: {missing_in_2}")
    print()

    # 3. Check Time Intervals (Assuming your time column is named 'TIME' or similar)
    # Adjust 'TIME' if your timestamp column is named differently
    time_col = 'TIME' 
    print(f"[3] Time Interval Verification:")
    if time_col in df1.columns and time_col in df2.columns:
        # Calculate the gap between the first two rows
        interval_1 = df1[time_col].iloc[1] - df1[time_col].iloc[0]
        interval_2 = df2[time_col].iloc[1] - df2[time_col].iloc[0]
        
        print(f"    File 1 interval: {interval_1} seconds")
        print(f"    File 2 interval: {interval_2} seconds")
        
        if interval_1 == 10 and interval_2 == 10:
             print("    ✅ SUCCESS: Both files are safely running at 10-second intervals!")
        else:
             print("    ❌ WARNING: Interval mismatch! One or both files are not at 10s.")
    else:
        print(f"    ⚠️ Could not find a column named '{time_col}' to verify intervals.")

# Run the comparison
compare_csvs("Operation_csv_data/NORMAL/1.csv", "additional_normal_data/moc_75.csv")