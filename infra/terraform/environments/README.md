# Entornos de la plataforma (plan 15, A7)

Un mismo Terraform y un estado por entorno. Cada entorno tiene su `backend.hcl` (misma cuenta de estados, otra `key`) y su
`.tfvars`; los secretos van como variables de entorno (`TF_VAR_*`), nunca en estos archivos.

| Entorno | Para qué | Red | Réplicas del API | Modelo |
|---|---|---|---|---|
| `dev` | Desarrollo y pruebas de cambios | Pública (Static Web App + Container Apps) | 0–1 | El de desarrollo |
| `qa` | Validar cada etapa antes de producción, con pruebas de humo | **Privada**: Front Door + WAF en *Detection* | 1–2 | Azure OpenAI |
| `prod` | Uso diario | **Privada**: Front Door + WAF en *Prevention* | 2–5 | Azure OpenAI |

```bash
cp environments/qa.tfvars.example qa.tfvars          # y completar (fuera del repositorio público)
terraform init -reconfigure -backend-config=backend-qa.hcl   # key = "cloudops-qa.tfstate"
terraform plan -var-file=qa.tfvars -out=tfplan        # revisar
terraform apply tfplan                                # por separado
```

Después del primer apply con red privada:

1. **Aprobar la conexión de Private Link** de Front Door en el entorno interno de Container Apps (una vez):
   `az network private-endpoint-connection list --id $(terraform output -raw ...)` y `approve` la pendiente.
2. **Imagen del panel** con el API en la misma dirección y el inicio de sesión del entorno, publicarla en el registro y
   pasarla en `web_image`:
   ```bash
   docker build --build-arg VITE_API_URL=/ --build-arg VITE_AZURE_AD_CLIENT_ID=$(terraform output -raw spa_client_id) \
     --build-arg VITE_AZURE_AD_TENANT_ID=$(terraform output -raw tenant_id) --build-arg VITE_API_SCOPE=$(terraform output -raw api_scope) frontend/
   ```
   En el primer apply no existe todavía: cualquier imagen que sirva en el puerto 80 deja crear el entorno.
3. **Base de datos**: `scripts/db-bootstrap.sh` (migraciones y usuario de la identidad del API). Con red privada enciende el
   acceso público de la base solo mientras corre; si la política de la empresa no lo permite, ejecutarlo desde la VNet.
4. **Pruebas de humo** contra la URL de Front Door (`terraform output frontend_url`): `/` responde el panel, `/api/inventory/health`
   el API, y ningún otro nombre de la plataforma resuelve a una IP pública (`nslookup` de la base, el storage y Azure OpenAI
   desde fuera de la VNet no deben dar acceso).

Dependencias de red del tenant: que `vnet_address_space` no choque con las redes de la empresa; si los clústeres AKS envían
fotos al storage de la plataforma, necesitan llegar a su endpoint privado (peering o endpoint en su VNet).
