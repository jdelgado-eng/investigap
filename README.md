# InvestiGAP · Revisión 4 

Plataforma académica modular para organizar un corpus documental, construir un único informe de Estado del Arte, consultar la trazabilidad de las fuentes y calcular **automáticamente** métricas técnicas de evaluación del modelo (LLM-as-a-Judge).

La estructura del documento sigue la *Guía académica para la investigación* (PUCP, 2021) y la redacción analítica sigue a Rodríguez-Sánchez (2026). Los cinco principios de Londoño et al. (2016) (finalidad, coherencia, fidelidad, integración y comprensión) operan como requisitos de calidad de cada sección. La plataforma no realiza búsquedas externas: analiza los PDF que el investigador proporciona.

## Instalación

Requiere Python 3.11 o posterior.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

## Configuración (servidor, nunca en la interfaz)

| Clave | Para qué |
|---|---|
| `GEMINI_API_KEY` | Servicio Gemini |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Envío del código de verificación del registro |

Todo lo siguiente se puede definir **en un `secrets.toml`** (p. ej. `INVESTIGAP_JUDGE_MODEL = "gemini-3.8-flash"`) o como variable de entorno (ver `investigap/config.py`):

| Variable | Valor por defecto | Descripción |
|---|---|---|
| `INVESTIGAP_MODEL` | `gemini-3.5-flash` | Modelo que redacta el Estado del Arte |
| `INVESTIGAP_MODEL_FALLBACKS` | `gemini-3.8-flash` | Respaldos ante 503/429 o modelo retirado (lista separada por comas) |
| `INVESTIGAP_JUDGE_MODEL` | `gemini-3.8-flash` | Modelo juez (distinto del redactor para reducir el sesgo de autoevaluación) |
| `INVESTIGAP_MAX_PAPERS` | `5` | PDF por caso (usa `10` para el ensayo de robustez) |
| `INVESTIGAP_RETENTION_HOURS` | `72` | Horas que se conservan los PDF y su índice remoto |
| `INVESTIGAP_CALL_DEADLINE_S` | `240` | Tope de espera por operación con Gemini |
| `INVESTIGAP_DEV_SHOW_CODE` | vacío | `1` muestra el código en pantalla SIN SMTP (solo desarrollo local) |

Google retira modelos con el tiempo. Si un modelo ya no está disponible (error 404), la pasarela pasa sola al siguiente; y `python diagnostico_gemini.py` te dice qué modelos responden hoy con tu clave y qué escribir en `secrets.toml`.

## Módulos

| Módulo | Función |
|---|---|
| Registros | Delimita el tema (1 a 5 palabras clave), registra los PDF y lanza el análisis **en segundo plano**. Avisa si los metadatos de un PDF parecen incorrectos antes de analizar. |
| Resultados | Avance en vivo, **vista previa de las páginas del PDF** (lo que ves es lo que descargas) y descarga en PDF español/inglés; Word como formato editable. |
| Dashboard | PEM, TCF, FC, TAF, TAB, TAR e IGA calculados automáticamente tras cada reporte, con gráficas, ítems auditados y CSV. |
| Repositorio | Tus PDF (privados y temporales), corrección de metadatos y consulta Crossref. |

## Cómo se genera el Estado del Arte

En vez de una sola llamada enorme, el análisis se divide en etapas pequeñas con checkpoint:

1. Indexación de los PDF en paralelo (File Search).
2. Matriz de literatura y categorías temáticas (1 llamada).
3. Cinco secciones del cuerpo **en paralelo** (panorama temático, enfoques, patrones y comparación, limitaciones, vacíos).
4. Introducción y reflexiones finales, sin File Search (rápidas).
5. Título en inglés, resumen, abstract y keywords.

Si una etapa falla, «Reanudar» solo repite lo que falta. Las citas en texto y las **referencias APA 7 las genera el código** a partir de los metadatos, no el modelo.

## Auditoría automática (LLM-as-a-Judge)

Al terminar cada reporte, en segundo plano y sin afectarlo si falla:

- **PEM**: un juez compara los metadatos extraídos con el texto de la portada de cada PDF.
- **TCF**: Python comprueba qué artículos cargados cita el cuerpo del reporte.
- **TAF / TAB / TAR**: un juez con acceso al corpus (File Search) devuelve un JSON con la **lista** de afirmaciones, citas e inferencias/brechas evaluadas; Python lo valida, cuenta y aplica las fórmulas. **FC = 100 − TAF.**

Límites: una auditoría automática también puede equivocarse; el Dashboard muestra los ítems para contrastar una submuestra con juicio humano. Estas métricas no reemplazan la evaluación de las dimensiones de la variable dependiente por jueces expertos.

## Cuentas, datos y seguridad

- El registro exige **verificar el correo** con un código de 6 dígitos (vence en 10 min, 5 intentos, reenvío limitado). Sin SMTP configurado el registro se deshabilita.
- Cada usuario solo ve sus propios PDF y casos. Los PDF y su File Search Store se eliminan automáticamente a las `INVESTIGAP_RETENTION_HOURS` horas (también hay un botón «Eliminar mis documentos ahora»). Los reportes y métricas se conservan. Los datos creados antes de la revisión 4 (sin propietario) no se borran automáticamente.
- La base SQLite y los PDF se guardan en `data/`. Excluye `data/`, `users_db.json` y `.streamlit/secrets.toml` del repositorio.

## Pruebas

```bash
python -m pytest -q
python -m compileall -q app.py investigap tests
```

Verifican extracción bibliográfica, fórmulas, citas, autenticación por código, aislamiento y retención, juez, pipeline reanudable y exportación. 
