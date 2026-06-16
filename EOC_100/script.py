import pyodbc
import pandas as pd
import os
import glob

def export_mdb_to_csv(mdb_filename, output_folder):
    """Extracts all tables from an .mdb file and saves them as CSVs."""
    
    # Get the absolute path to the database file
    db_path = os.path.abspath(mdb_filename)
    
    # Connection string for Microsoft Access
    conn_str = (
        r'DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};'
        rf'DBQ={db_path};'
    )
    
    try:
        print(f"\n[{mdb_filename}] Connecting...")
        conn = pyodbc.connect(conn_str)
        cursor = conn.cursor()
        
        # Fetch all table names, ignoring system tables (which usually start with MSys)
        tables = [
            table.table_name for table in cursor.tables(tableType='TABLE')
            if not table.table_name.startswith('MSys')
        ]
        
        if not tables:
            print(f"[{mdb_filename}] No user tables found.")
            return

        print(f"[{mdb_filename}] Found {len(tables)} tables: {tables}")
        
        # Iterate through each table, load it into pandas, and export to CSV
        for table in tables:
            print(f"  -> Exporting [{table}]...")
            query = f"SELECT * FROM [{table}]"
            
            # Read SQL directly into a pandas DataFrame
            df = pd.read_sql(query, conn)
            
            # Save to CSV using the MDB filename as a prefix to avoid overwriting 
            # if two databases have tables with the same name
            base_name = os.path.splitext(os.path.basename(mdb_filename))[0]
            csv_filename = f"{base_name}_{table}.csv"
            csv_path = os.path.join(output_folder, csv_filename)
            
            df.to_csv(csv_path, index=False)
            
        conn.close()
        print(f"[{mdb_filename}] Success! Finished processing.")
        
    except pyodbc.Error as e:
        print(f"[{mdb_filename}] Database Error: {e}")
    except Exception as e:
        print(f"[{mdb_filename}] An error occurred: {e}")

if __name__ == "__main__":
    # Create a folder to hold all the extracted CSVs
    output_dir = "extracted_csv_files"
    os.makedirs(output_dir, exist_ok=True)
    
    # Find all .mdb files in the current directory
    # (You can change "*.mdb" to a specific path like "C:/my_folder/*.mdb" if needed)
    files_to_convert = glob.glob("*.mdb")
    
    if not files_to_convert:
        print("No .mdb files found in the current folder.")
        print("Make sure to place this script in the same folder as your database files.")
    else:
        print(f"Found {len(files_to_convert)} database(s) to process.")
        
        for file in files_to_convert:
            export_mdb_to_csv(file, output_dir)
            
        print(f"\nAll done! Check the '{output_dir}' folder for your CSV files.")