import os
import glob
import pandas as pd
import re

# Define the target folder where the CSVs are located
folder_path = 'extracted_csv_files'

# Get the name of the root directory where the script is running
root_dir_name = os.path.basename(os.path.abspath('.'))
output_filename = f"{root_dir_name}.csv"

# --- Part 1: Merge PlotData.csv files ---
print("Starting merge process...")

search_pattern = os.path.join(folder_path, '*_PlotData.csv')
plot_files = glob.glob(search_pattern)

if not plot_files:
    print(f"No PlotData files found in '{folder_path}'. Please check the path.")
else:
    # Sort files numerically by the prefix (1, 2, 3... x)
    plot_files.sort(key=lambda f: int(re.search(r'(\d+)_PlotData\.csv', os.path.basename(f)).group(1)))

    merged_dataframes = []

    for file in plot_files:
        file_name = os.path.basename(file)
        file_num = int(re.search(r'(\d+)_PlotData\.csv', file_name).group(1))

        # Read the CSV
        df = pd.read_csv(file)

        # Filter out TIME = 0.0 for files after the first one
        if file_num > 1:
            if 'TIME' in df.columns:
                df = df[df['TIME'] != 0.0]
            else:
                print(f"Warning: 'TIME' column not found in {file_name}.")

        merged_dataframes.append(df)
        print(f"Processed and added: {file_name}")

    # Combine all DataFrames
    final_df = pd.concat(merged_dataframes, ignore_index=True)
    
    # Save the merged result in the root directory
    final_df.to_csv(output_filename, index=False)
    print(f"\n✅ Successfully saved merged file as: {output_filename}")


# --- Part 2: Delete ListPlotVariables.csv files ---
print("\nStarting cleanup process...")

list_files_pattern = os.path.join(folder_path, '*_ListPlotVariable*.csv')
list_files = glob.glob(list_files_pattern)

if not list_files:
    print("No ListPlotVariables files found to delete.")
else:
    for file in list_files:
        try:
            os.remove(file)
            print(f"🗑️ Deleted: {os.path.basename(file)}")
        except Exception as e:
            print(f"❌ Error deleting {file}: {e}")

print("\nScript execution completed.")