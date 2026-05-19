import re

file_path = "helm/radius-apisix/templates/freeradius/stack-deployments-services.yaml"
with open(file_path, 'r') as f:
    content = f.read()

content = content.replace("cpu: 100m", "cpu: 1")
content = content.replace("memory: 32Mi", "memory: 256Mi")
content = content.replace("memory: 64Mi", "memory: 512Mi")
content = content.replace("cpu: 50m", "cpu: 250m")
content = content.replace("memory: 16Mi", "memory: 128Mi")

with open(file_path, 'w') as f:
    f.write(content)
