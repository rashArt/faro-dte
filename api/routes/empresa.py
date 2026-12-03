"""
api/routes/empresa.py — La empresa de la instancia (docs/deploy/PLAN.md, fase 7).

Una instancia atiende a una sola empresa, así que estas rutas no llevan id ni RUT:

    GET  /api/v1/empresa               datos, ambiente, certificado y qué falta para producción
    PUT  /api/v1/empresa               crear la empresa o actualizar sus datos
    PUT  /api/v1/empresa/certificado   subir el certificado con que firma
    PUT  /api/v1/empresa/ambiente      pasar de demo a certificación y a producción (o volver)
    GET  /api/v1/empresa/folios        folios disponibles y vencimiento de cada CAF
    PUT|GET|DELETE /api/v1/empresa/webhook   aviso de estado de los documentos (solo administrador)
    POST /api/v1/empresa/webhook/prueba      manda un "ping" firmado al webhook
    PUT|GET|DELETE /api/v1/empresa/logo      logo de la empresa para el PDF (solo administrador)

Leer lo puede cualquier credencial (el administrador o un token de integración); cambiar algo,
solo el administrador: los tres PUT responden 403 a un token. Reemplazan, para una instalación
de servidor, a `/api/v1/keystore/negocios/*` (que sigue para la interfaz heredada).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field

from api.util import leer_upload_sincrono
from core import empresa, logo
from core.auth import requerir_administrador, requerir_autenticacion
from core.autorizacion import actor
from core.errors import RecursoNoEncontrado
from core.servicios import avisos

router = APIRouter(prefix="/api/v1/empresa", tags=["Empresa"])


class EmpresaIn(BaseModel):
    """Los datos que van en la carátula de cada documento. `rut` solo hace falta para crear la
    empresa. En modo demo (`simulacion`) no se consulta al SII: envía también `razon_social`. En
    certificación o producción la razón social se completa desde el registro del SII. Los campos
    ausentes no se tocan. Largos: los del XSD del SII."""
    rut: Optional[str] = Field(None, description="RUT de la empresa, ej: 76111111-6 (solo al crearla)")
    razon_social: Optional[str] = Field(None, max_length=100)
    giro: Optional[str] = Field(None, max_length=80)
    codigo_actividad: Optional[int] = None
    direccion: Optional[str] = Field(None, max_length=70)
    comuna: Optional[str] = Field(None, max_length=20)
    ciudad: Optional[str] = Field(None, max_length=20)
    email: Optional[str] = Field(None, max_length=80)
    telefono: Optional[str] = Field(None, max_length=20)


class WebhookIn(BaseModel):
    """A dónde avisar cada cambio de estado de un documento (docs/specs/envio/01-aviso-de-estado.md)."""
    url: str = Field(..., max_length=500, description="URL http o https que recibe el aviso (POST JSON firmado)")
    secreto: Optional[str] = Field(None, description="Secreto de la firma HMAC, 32 a 200 caracteres. Sin él: "
                                   "se conserva el anterior o, la primera vez, Faro genera uno y lo devuelve una sola vez")
    activo: bool = Field(True, description="false: deja de avisar sin borrar la configuración")


class AmbienteIn(BaseModel):
    ambiente: str = Field(..., description="simulacion (demo) | certificacion | produccion")
    confirmar_rut: str = Field(..., description="El RUT de la empresa, repetido: confirma que el cambio es a propósito")


@router.get("", summary="La empresa de la instancia: datos, ambiente, certificado y qué falta para producción")
def ver_empresa(
    consultar_sii: bool = Query(False, description="Comprobar también en el SII si la empresa está "
                                "autorizada en producción (consulta en línea)"),
    usuario: dict = Depends(requerir_autenticacion),
) -> dict:
    return empresa.estado(consultar_sii=consultar_sii)


@router.put("", summary="Crear la empresa o actualizar sus datos (solo administrador)")
def guardar_empresa(body: EmpresaIn, usuario: dict = Depends(requerir_administrador)) -> dict:
    """La primera vez crea la empresa (hace falta `rut`); después actualiza sus datos. Con el RUT
    de otra empresa responde 409: cada empresa tiene su propia instancia. La empresa nace en el
    ambiente inicial de la instancia (`SII_AMBIENTE`): en demo (`simulacion`) basta un RUT bien
    formado; en certificación o producción el RUT debe estar en el registro del SII."""
    datos = body.model_dump(exclude_unset=True, exclude={"rut"})
    empresa.guardar(usuario["id"], body.rut, datos)
    return empresa.estado()


@router.put("/certificado", summary="Subir el certificado digital con que firma la empresa (solo administrador)")
def subir_certificado(
    archivo: UploadFile = File(..., description="Certificado .p12 / .pfx"),
    password: str = Form(..., description="Contraseña del certificado"),
    nombre: Optional[str] = Form(None, description="Nombre descriptivo (opcional)"),
    usuario: dict = Depends(requerir_administrador),
) -> dict:
    """Se valida con su contraseña y se guarda cifrado (L6). Devuelve sus metadatos, nunca el
    archivo ni la contraseña. Subir otro lo reemplaza."""
    return empresa.guardar_certificado(leer_upload_sincrono(archivo), password, nombre)


@router.put("/ambiente", summary="Cambiar el ambiente de la empresa: demo, certificación o producción (solo administrador)")
def cambiar_ambiente(body: AmbienteIn, usuario: dict = Depends(requerir_administrador)) -> dict:
    """Desde el cambio, lo que se emite sale con los CAF y la numeración del ambiente nuevo. Lo
    emitido antes queda en su ambiente. Salir de demo (`simulacion`) a certificación valida el
    RUT en el SII: si no lo conoce responde 409 `requisitos_certificacion`. Pasar a producción
    exige datos de la empresa completos, certificado vigente, un CAF de producción, secretos
    seguros y la autorización del SII: si falta algo responde 409 `requisitos_produccion` con la
    lista. Volver a certificación o a demo no pide requisitos."""
    resultado = empresa.cambiar_ambiente(body.ambiente, body.confirmar_rut, actor(usuario))
    return {**resultado, "empresa": empresa.estado()}


@router.get("/folios", summary="Folios disponibles por tipo de documento y vencimiento de cada CAF")
def ver_folios(
    ambiente: Optional[str] = Query(None, description="simulacion | certificacion | produccion (por defecto, el actual)"),
    usuario: dict = Depends(requerir_autenticacion),
) -> dict:
    return empresa.folios(ambiente)


@router.get("/webhook", summary="El webhook del aviso de estado, sin el secreto (solo administrador)")
def ver_webhook(usuario: dict = Depends(requerir_administrador)) -> dict:
    return avisos.ver()


@router.put("/webhook", summary="Configurar el webhook del aviso de estado (solo administrador)")
def guardar_webhook(body: WebhookIn, usuario: dict = Depends(requerir_administrador)) -> dict:
    """Desde ahora, cada cambio de estado de un documento se avisa con un POST firmado
    (`X-Faro-Firma: t=<unix>,v1=<HMAC-SHA256(secreto, "<t>.<cuerpo>")>`). El secreto se guarda
    cifrado y no se vuelve a mostrar; si Faro lo generó, viene en `secreto` solo en esta respuesta."""
    return avisos.guardar(body.url, body.secreto, body.activo)


@router.delete("/webhook", summary="Dejar de avisar: borrar el webhook (solo administrador)")
def borrar_webhook(usuario: dict = Depends(requerir_administrador)) -> dict:
    return avisos.borrar()


@router.post("/webhook/prueba", summary="Mandar un ping firmado al webhook y ver qué respondió (solo administrador)")
def probar_webhook(usuario: dict = Depends(requerir_administrador)) -> dict:
    return avisos.probar()


@router.put("/logo", summary="Subir el logo de la empresa para el PDF (solo administrador)")
def subir_logo(
    archivo: UploadFile = File(..., description="PNG o JPEG, hasta 200 KB y 2000 px por lado"),
    usuario: dict = Depends(requerir_administrador),
) -> dict:
    """Se dibuja en el encabezado de los PDF que se generen desde ahora (no cambia los ya
    generados). Reemplaza el anterior. Si no es PNG o JPEG, pesa más de 200 KB o mide más de
    2000 px, responde 422 `logo_invalido`."""
    contenido = leer_upload_sincrono(archivo)   # el tope de 200 KB lo valida `logo` (422 logo_invalido)
    return {"logo": logo.guardar(empresa.exigir()["rut"], contenido)}


@router.get("/logo", summary="El logo de la empresa (solo administrador)")
def ver_logo(usuario: dict = Depends(requerir_administrador)) -> Response:
    ruta = logo.ruta(empresa.exigir()["rut"])
    if ruta is None:
        raise RecursoNoEncontrado("La empresa no tiene logo.", codigo="sin_logo")
    tipo = "image/png" if ruta.suffix == ".png" else "image/jpeg"
    return Response(ruta.read_bytes(), media_type=tipo)


@router.delete("/logo", summary="Quitar el logo de la empresa (solo administrador)")
def borrar_logo(usuario: dict = Depends(requerir_administrador)) -> dict:
    if not logo.borrar(empresa.exigir()["rut"]):
        raise RecursoNoEncontrado("La empresa no tiene logo.", codigo="sin_logo")
    return {"borrado": True}
