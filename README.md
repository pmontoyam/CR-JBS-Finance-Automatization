# Centro de Búsqueda Bancaria — JLL Finance

App web local para subir extractos bancarios (PDF/Excel), extraer los
movimientos automáticamente, consultarlos con filtros y guardar la
**evidencia** (página del PDF y recorte de la fila) de cada movimiento.

## Requisitos
- **Python 3.10 o superior** instalado en Windows.
  Descárgalo de https://www.python.org/downloads/ y durante la instalación
  marca la casilla **"Add Python to PATH"**.

## Cómo iniciar (Windows)
1. Doble clic en **`INICIAR.bat`**.
2. La primera vez tarda un par de minutos (instala dependencias).
3. Se abre el navegador en **http://localhost:8000**.
4. Para detener la app: cierra la ventana negra.

## Cómo se usa
1. **Arrastra** los PDFs de extractos a la zona de carga (o haz clic para elegir).
2. La app detecta el banco, extrae los movimientos y los guarda.
3. Usa los **filtros** (banco, cuenta, fecha, monto, tipo, texto) para buscar.
4. En cada movimiento, los enlaces **"fila"** y **"página"** muestran la
   evidencia recortada del PDF original.
5. **Exportar CSV** descarga los resultados filtrados para el registro contable.

## Usuarios y acceso (login)
La app pide login. El usuario inicial es **admin / admin** — cámbialo al entrar
(botón "Cambiar contraseña" arriba a la derecha).

- Cada usuario ve **solo las cuentas que tiene asignadas**. Los administradores ven todo.
- En la pestaña **Administración** (solo admin) puedes:
  - Crear/eliminar usuarios y marcarlos como administradores.
  - **Asignar acceso** a cada usuario con reglas, fáciles de cambiar:
    - **Cuenta**: número de cuenta exacto.
    - **Banco**: GALICIA, HSBC, SCOTIA, CITIBANK o BOFA.
    - **País (moneda)**: ARS, MXN, PEN, JMD, USD, etc.
    Un usuario puede tener varias reglas (p.ej. "banco HSBC" + "cuenta 0085267-0").
  - Resetear la contraseña de cualquier usuario.
- Solo los administradores pueden **cargar archivos**.

## Filtros en la búsqueda
- Arriba: el panel de filtros general (banco, cuenta, moneda, tipo, fechas, montos, texto).
- **Debajo de cada encabezado de columna** hay filtros rápidos: texto (banco,
  descripción, cuenta), rango de fechas, y rangos mín/máx para débito y crédito.
  Filtran al escribir.

## Dashboard
La pestaña **Dashboard** muestra, respetando lo que cada usuario puede ver:
- Totales (movimientos, débitos, créditos).
- Gráfico de movimientos por fecha.
- Desglose por banco y por moneda.
- Tabla de detalle por cuenta.
Puedes filtrar por **grupo de cuentas**, por **cuenta específica** y por rango de fechas.

### Grupos de cuentas (dashboard)
- **Automáticos**: por banco y por moneda (se calculan solos).
- **Personalizados**: el admin los crea en Administración → "Grupos de cuentas"
  (p.ej. "Tesorería LATAM" con un conjunto de cuentas elegidas).

## Duplicados
Si un movimiento ya existe (mismo banco, cuenta, fecha, montos y descripción),
se marca con la etiqueta **DUP** y se cuenta en "posibles duplicados".
**No se bloquea ni se borra** — solo se avisa.

## Bancos soportados
- **Galicia (Argentina)** — PDF. Office Banking.
- **HSBC (MX/UY/ARG)** — PDF. "Report date range".
- **Scotiabank (Trinidad/Jamaica)** — PDF. "Previous Day Activity Report" (cubre los tres tipos CNDT, BP y MS).
- **Citibank (Perú)** — PDF. "Estado de Cuenta / Reporte Diario" (multi-cuenta, salta páginas sin actividad).
- **BOFA / Corporate (AR/CL/CO/CR)** — Excel (.xlsx/.xls). "Extracto de Cuenta". (banco: CORPORATE)
- **Bank of America (BOFA GLA y BOFA MX)** — PDF. "All Data GLA accounts" / "Mexico Accounts", reporte multi-cuenta de Bank of America. (banco: BOFA)

Cada parser detecta su banco automáticamente por el nombre del archivo y/o por el contenido, así que solo tienes que arrastrar los archivos.

## Cómo agregar un banco nuevo (para el desarrollador)
1. Crea `parsers/<banco>.py` con una clase que herede de `BankParser`
   (mira `parsers/galicia.py` como ejemplo). Implementa:
   - `detect(filename, first_page_text)` → decide si maneja el archivo.
   - `parse(pdf, source_file)` → devuelve una lista de `Transaction`
     con sus coordenadas (`page`, `bbox_top`, `bbox_bottom`) para la evidencia.
2. Regístralo en `parsers/registry.py` (impórtalo y añádelo a `PARSERS`).
3. Reinicia la app. El resto del sistema no se toca.

## Estructura
```
bankcenter/
  app.py              API FastAPI + sirve el frontend
  db.py               base de datos de transacciones (SQLite)
  auth_db.py          usuarios, asignaciones, sesiones y grupos
  evidence_gen.py     genera los PNG de evidencia
  parsers/            un parser por banco
    base.py           clase base + utilidades de montos
    galicia.py hsbc.py scotia.py citibank.py bofa.py
    registry.py       registro de parsers
  static/
    index.html        app principal (búsqueda, dashboard, admin)
    login.html        pantalla de ingreso
    app.js            lógica del frontend
  uploads/            archivos subidos
  evidence/           imágenes de evidencia generadas
  storage/            base de datos SQLite (incluye usuarios y asignaciones)
```

## Notas
- Todo corre **en tu PC**: ningún dato sale a internet.
- La base de datos es un archivo (`storage/bankcenter.db`); para empezar de
  cero, ciérrala y bórralo.

---

## Roles de usuario (v2)
La plataforma ahora maneja roles múltiples por usuario. Un usuario puede tener
varios roles a la vez. Se asignan en Administración → Usuarios → "Editar roles".

- **Administrador**: acceso total, sin restricciones.
- **Tesorería**: solo cargar y eliminar movimientos bancarios.
- **Client Finance**: identifican movimientos y crean/editan/envían cash applications.
- **R2R**: revisan los cash applications y los aprueban o rechazan (con comentario).
- **O2C India**: procesan los cash applications aprobados (paso final).

## Módulo: Cuentas Bancarias (catálogo)
Pestaña "Cuentas Bancarias" (solo Admin). Cada cuenta tiene un **Bank Account único**
más ~24 campos opcionales (Bank Name, Country, Business Unit, Currency, GL Account,
Alt Account, Owner, etc.), todos de máximo 254 caracteres.
- "Nueva cuenta" / "editar": captura manual.
- "Importar (Excel/CSV)": pega datos desde Excel (con encabezados) para cargar en lote.
- "Gestionar campos": agrega o quita campos del catálogo sin tocar código.

## Módulo: Retenciones / Withholding (catálogo)
Pestaña "Retenciones" (solo Admin). Campos: WH GL Account, WH Alt Account,
WH Description, WH Short Description y Business Unit. En el cash application, el
dropdown de retenciones se filtra por el Business Unit de la cuenta elegida.

## Módulo: Cash Application
Pestaña "Cash Application" (Client Finance, R2R, O2C India, Admin).
- Por cada pago se elige la cuenta (muestra sus datos), y se captura Client, Project,
  Comments y Monto aplicado. Un movimiento puede dividirse en varios cash applications.
- **Billing recognition**: tabla de líneas (Document Number + Total with VAT).
- **Withholding**: varias retenciones por cash app, filtradas por Business Unit.
- **Workflow**: Borrador → Por revisar → Aprobado → Procesado. Si R2R rechaza,
  vuelve a Client Finance (con comentario) para corregir y reenviar.
- Filtros por estado con contadores en la parte superior.

## IMPORTANTE al actualizar a v2
Esta versión agrega tablas nuevas (roles, cuentas, retenciones, cash applications).
La base de datos se migra sola al arrancar (no pierdes usuarios ni movimientos):
los usuarios admin existentes reciben automáticamente el rol "admin".
Si prefieres empezar limpio, borra `storage\bankcenter.db` y arranca de nuevo
(usuario inicial admin / admin).

---

## Novedades v3

### Nuevos formatos de Excel soportados
- **CashPro de Bank of America** (BOFA Chile en inglés y Control MX en español):
  detecta el formato por contenido, columnas As of Date / Currency / Bank ID
  Description / Account Number / Data Type / Amount (o sus equivalentes en español).
- **Citibank Colombia**: formato tabular con Debit/Credit y Transaction Amount.
El ruteo de Excel ahora reconoce el banco por el CONTENIDO del archivo, no por el nombre.

### Auditoría (trazabilidad)
Pestaña "Auditoría" (todos pueden verla, nadie la edita). Registra create/update/
delete/submit/approve/reject/process/identify/upload/revert sobre cash apps,
usuarios, cuentas, retenciones y archivos, con usuario, fecha/hora y detalle.

### País, Custom Bank Name y estado en la búsqueda
- Nuevos filtros: País (viene de la fuente), Custom Bank Name (del catálogo de
  cuentas), y Estado del Cash App (sin cash app / borrador / por revisar / etc.).
- Nuevo campo "Custom Bank Name" en el catálogo de cuentas bancarias.

### Validación de monto en el cash app
Monto de la transacción = Σ Billing recognition − Σ Withholdings + Ajuste menor.
Se valida en vivo; avisa al guardar y BLOQUEA el envío a R2R si no calza.
El "ajuste menor" permite calzar redondeos del cliente.

### Comentarios por línea
Cada factura (Billing recognition) y cada retención (Withholding) tiene su propio
campo de comentarios.

### Cuentas faltantes
Botón "Generar cuentas faltantes" en el catálogo: crea una cuenta EN BLANCO por
cada cuenta detectada en los movimientos que aún no exista, marcada como
"Falta completar" para identificarlas. Las completas se marcan en verde.

### Grupos asignables a usuarios
En Administración → Usuarios → "Editar grupos": se asignan grupos de cuentas a un
usuario (con opción "seleccionar todos"). El acceso del usuario es la SUMA de sus
reglas individuales MÁS las cuentas de sus grupos.

### Devolver/cambiar estado del cash app
Solo un administrador puede cambiar manualmente el estado de un cash app
(botón "cambiar estado" en la lista).

### Carga con progreso en vivo
Al cargar archivos se ven uno por uno: en cola → procesando → resultado, con barra
de % de avance, para detectar si alguno falla o se tarda.

### Biblioteca de archivos
Pestaña "Archivos": lista todo lo cargado (archivo, banco, movimientos, duplicados,
estado, fecha). Tesorería/Admin pueden eliminar un archivo, lo que borra también
todos sus movimientos.

### Roles que pueden cargar/eliminar archivos
Tesorería y Admin.

---

## Novedades v4

1. **Modo oscuro** — botón 🌙/☀️ en el encabezado; recuerda tu preferencia.
2. **Idioma ES/EN** — selector en el encabezado; traduce menús, filtros, encabezados y botones. Las etiquetas de datos (estados que tú creas) quedan en el idioma en que se capturaron.
3. **Grupos solo Client Finance** — los grupos de cuentas solo se asignan a usuarios con rol Client Finance (o Admin).
4. **Ver comprobante** — columna "Comprobante" en búsqueda con enlaces "fila" y "página" a la evidencia del extracto.
5. **Solo créditos** — "+ cash app" solo aparece en créditos; los débitos se clasifican con "cambiar estado".
6. **Estados de seguimiento configurables** — cada movimiento tiene estado (sin identificar, identificado, revisado, excluido, otros). Cualquiera cambia el estado desde búsqueda; solo Admin agrega/borra estados en Administración. Pensado para MX (marcar sin hacer cash app) y para excluir créditos.
7. **Retenciones en positivo** — se capturan en positivo y el cálculo siempre las resta.
8. **Formato de números** — montos del cash app con separador de miles y decimales, tolerante a 1.234,56 y 1,234.56.
9. **País / Moneda / Custom Bank Name** — nuevas columnas en la tabla de búsqueda (Custom Bank Name viene del catálogo de cuentas).
10. **Adjuntos en cash app** — archivos de soporte reales (PDF, imágenes) por cash application; se suben al editar, se descargan y se borran. Carpeta `attachments/`.
11. **Totales en la tabla de cash apps** — total de facturas, retenciones, ajuste y número de adjuntos por fila, sin abrir el detalle.

> La base de datos se migra sola al iniciar (agrega columnas y siembra los estados base). No necesitas borrar `bankcenter.db` salvo que quieras empezar de cero. Para actualizar, reemplaza los archivos conservando tu carpeta `.venv`.

---

## Novedades v5 (mejoras grandes en 7 fases)

**Fase 1 — Experiencia de uso**
- Diálogos rediseñados: en vez de las ventanas del navegador, ahora hay modales y avisos (toasts) propios, que respetan el modo oscuro. Cambiar el estado de un movimiento o de un cash app es un menú con colores, no texto libre.
- Adjuntos rediseñados: zona de arrastrar/soltar (como la de extractos), ubicada arriba del formulario. Se pueden agregar/eliminar solo cuando el cash app está en borrador o rechazado.
- Desde la búsqueda, los cash apps relacionados a un movimiento son clicables y abren su detalle.

**Fase 2 — Soporte de Excel y trazabilidad**
- Los movimientos que vienen de Excel muestran "ver origen" (archivo, hoja y número de fila) para rastrear la transacción en el documento.
- Historial de cambios visible en el detalle del cash app: quién, qué acción y cuándo (incluye cambios de estado).

**Fase 3 — Carga masiva de catálogos**
- En cuentas, retenciones, usuarios, grupos y estados: botones para Descargar datos, bajar una Plantilla y Cargar archivo (CSV). La carga crea nuevos y actualiza existentes por su clave. Los CSV abren directo en Excel.

**Fase 4 — Reportes y seguimiento**
- Módulo de Reportes con tarjetas resumen, gráficos (por país, banco, estado de seguimiento, estado de cash app, línea de tiempo) y tabla de productividad por usuario. Exporta el resumen a CSV. El seguimiento quedó integrado aquí.
- Los gráficos usan Chart.js (requiere internet); si no hay conexión, se muestran como barras en HTML para que nunca queden vacíos.

**Fase 5 — Bandeja por rol y notificaciones**
- "Mi bandeja": cada usuario ve lo que le toca según su rol (Client Finance: por trabajar y sin identificar; R2R: por revisar; O2C: por procesar).
- Centro de notificaciones (campana en el encabezado): avisa a R2R cuando hay algo por aprobar, al creador cuando le aprueban/rechazan/procesan, etc.

**Fase 6 — Versionado y API de integración**
- Cada cash app guarda versiones (snapshots) en cada cambio; se pueden ver y abrir desde el detalle.
- API de integración con clave (header X-API-Key): `GET /api/v1/cash-apps?state=approved` y `GET /api/v1/cash-apps/{id}` para que sistemas externos (ERP/contabilidad) consuman los datos. Las claves se generan en Administración.

**Fase 7 — Soporte / tickets**
- Módulo de Soporte con tablero kanban (Abierto, En progreso, Resuelto, Cerrado) y vista de lista. Cada ticket tiene prioridad, categoría, asignación y un chat con trazabilidad por autor y fecha. Las tarjetas se arrastran entre columnas.

> Todo el esquema se migra solo al iniciar (nuevas tablas y columnas se crean automáticamente). Para actualizar, reemplaza los archivos conservando tu carpeta `.venv`.
