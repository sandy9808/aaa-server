import re
import os

base_dir = "/Users/sandeep383.kumar/Downloads/IoT- AAA Proxy 2/radius-500tps-system/helm/radius-apisix"
target_yaml = os.path.join(base_dir, "templates/freeradius/configmaps-from-files.yaml")

with open(target_yaml, 'r') as f:
    content = f.read()

def replace_files(match):
    filepath_str = match.group(1)
    file_path = os.path.join(base_dir, filepath_str)
    
    with open(file_path, 'r') as f:
        file_content = f.read()
        
    # indent by 4 spaces
    indented = "\n".join("    " + line if line else "" for line in file_content.split("\n"))
    return indented

# Match both direct .Files.Get and tpl
content = re.sub(r'\{\{- \.Files\.Get "(files/freeradius/[^"]+)" \| nindent 4 \}\}', replace_files, content)
content = re.sub(r'\{\{- tpl \(\.Files\.Get "(files/freeradius/[^"]+)"\) \. \| nindent 4 \}\}', replace_files, content)

with open(target_yaml, 'w') as f:
    f.write(content)

