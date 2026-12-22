#!/usr/bin/env python3
"""Pone en el mapa los logos que el equipo deja en la carpeta de Drive.

El equipo suelta la imagen en «Logos del mapa» con el nombre de la entidad. Este
script, que la GitHub Action ejecuta después de generar entities.geojson:
  - lista la carpeta y busca de qué entidad es cada archivo por su nombre,
  - convierte los que han cambiado a un PNG pequeño en logos/,
  - añade «logo_file» a esas entidades en entities.geojson,
  - deja en logos.json qué ha pasado con cada archivo (lo lee logos.html).

Dos reglas mandan sobre todo lo demás:
  - Poner el logo de otra entidad es peor que no ponerlo. Si el nombre deja
    dudas, no se publica y se apuntan las opciones.
  - Un fallo de Drive no puede tumbar el sync de datos ni quitar logos que ya
    estaban publicados. Se avisa y se dejan los de la última vez.

Uso:
    python3 scripts/logos.py [entities.geojson]
"""

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import unicodedata
from collections import defaultdict, namedtuple
from difflib import SequenceMatcher
from itertools import dropwhile

CARPETA = "application/vnd.google-apps.folder"
REINTENTOS = 5

# Cambiar este número si cambia la forma de convertir: obliga a rehacerlos todos.
RECETA = 1
LADO = 256
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELES = 60_000_000
FORMATOS = ("PNG", "JPEG", "WEBP", "GIF", "BMP", "AVIF")

# Tope de tiempo y de fallos seguidos bajando archivos. Lo que quede se hace en
# la siguiente ejecución: el sync de datos no puede quedarse esperando.
MAX_SEGUNDOS = 600
MAX_FALLOS_SEGUIDOS = 3

# Hasta estas bajas se comprueban una a una en Drive (ver comprobar_bajada).
BAJAS_COMPROBABLES = 3

# El ID acaba siendo nombre de archivo, y Pages no publica los que empiezan por «_».
ID_SEGURO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
PNG_PUBLICADO = re.compile(r"(" + ID_SEGURO.pattern + r")-([0-9a-f]{10})\.png")

# ─── Nombres ────────────────────────────────────────────────────────────────

EXTENSIONES = re.compile(
    r"(?:\s*\.(?:png|jpe?g|jfif|webp|gif|bmp|avif|svg|pdf|hei[cf]|tiff?|ai|eps|psd))+\s*$")
COPIA_DELANTE = re.compile(r"^\s*(?:(?:copia de|copy of)\s+)+")
COPIA_DETRAS = re.compile(r"(?:\s*\(\d+\)|[\s_-]+(?:copia|copy))+\s*$")

NEXOS = set("a al con de del e el en la las los o ong para por u un una y".split())

# La misma cosa escrita de dos maneras. Se aplica ya sin nexos.
EQUIVALENCIAS = (
    (("gran", "canaria"), "gc"),
    (("comisiones", "obreras"), "ccoo"),
    (("universidad", "laguna"), "ull"),
    (("asoc",), "asociacion"),
)

# Forma jurídica y apellidos que cada cual pone o quita. No sirven para decidir
# entre dos entidades: «Fundación Farrah» sigue sin decir cuál de las dos es.
TIPOS = {"asociacion", "federacion", "fundacion"}
FORMA = TIPOS | {"canaria", "espanola"}

# Palabras corrientes que por sí solas no señalan a nadie: «Empleo.png» no es el
# logo de la única entidad que lleva «empleo» en el nombre. Las que no están
# aquí ni son un lugar se toman como nombre propio.
GENERICAS = set("""
    accion acciones acogida agricultores alianza alma alumnas alumnos ambiental
    amigos amistad apoyo area arte asamblea asistencia asistencial asociaciones atencion ayuda
    barrio barrios benefica beneficencia bienestar buen buena casa catedra centro ciencias
    ciudadanos club cohesion colectivo colegio comercial comision comite comunidad consejo
    construccion cooperacion coordinadora corazon cultura cultural culturales culturas
    danzas delegacion deporte deportiva deportivo derechos desarrollo dignidad diocesana
    direccion diversas diversidad economico educacion educativa emigrantes empleo emprendedores
    entidad esperanza estudio estudios familia familiar for formacion foro general genero gestiones
    grupo hermanas hogar humanitaria humano humanos idioma igualdad inclusion infancia
    infantiles inmigracion inmigrantes insercion instituto insular integracion integral
    intercultural interculturales internacional intervencion investigacion isla islas juntas
    juvenil laboral libertad libertades luz mediacion mediadoras mediadores medioambiental
    menor menores migraciones migrantes moda moderna mujer mujeres multicultural
    mundo nacional nueva nuevas obra observatorio oficina oportunidades organizaciones
    orientacion padre participacion paz personas plataforma politicas popular
    promocion proteccion provincial proyecto pueblo puente racial radio raices raiz recreativa
    red refugiado refugiados refugio regional residentes servicio servicios sexual social socio
    sociocultural solar solidaria solidaridad sostenible soy sur norte the trabajadores
    tradiciones tramites union unida unidad unidas unido unidos universidad universitarios vecinas vecinos
    victimas vida virgen
""".split())

# Países y gentilicios: valen acompañados («Casa Honduras»), no solos. Hay cinco
# asociaciones de senegaleses y «Senegal.png» podría ser de cualquiera.
PAISES = set("""
    africa africanas africanos argentina argentinas argentinos bissau bolivia bolivianos brasil
    brasilena brasilenos brazil china chino colombia colombiana colombianos cuba cubanos
    dominicana ecuador ecuatorial ecuatoriana ecuatorianos espana europa finlandia francesa
    franco gambia gambiana ghana guinea guineana hispano honduras hindu india italia italianos
    leona leoneses mali malienses marroqui marruecos mauritanas mauritania nigeria nigerian
    noruego peru peruana sahara saharaui saharauis senegal senegalesas senegaleses sierra spain
    ucrania uruguay uruguayos venezolana venezolanos venezuela
""".split())

Grupo = namedtuple("Grupo", "nombre clave ids utiles tramos")


def palabras(texto):
    """Palabras en minúsculas, sin tildes ni signos y sin repetir seguidas."""
    s = unicodedata.normalize("NFD", str(texto or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"['’‘´`ʼ]", "", s)                      # Bahá'í = Bahai
    s = re.sub(r"(?<![^\W_])(?:[^\W_]\.){2,}[^\W_]?", lambda m: m.group().replace(".", ""), s)  # S.L. = SL
    salida = []
    for p in re.findall(r"[^\W_]+", s):
        if not salida or salida[-1] != p:
            salida.append(p)
    return salida


def palabras_archivo(nombre):
    """Lo mismo, quitando lo que añaden Drive y el ordenador: extensión, copias, «logo»."""
    s = unicodedata.normalize("NFC", str(nombre or "")).lower()
    antes = None
    while s != antes:
        antes = s
        s = EXTENSIONES.sub("", COPIA_DETRAS.sub("", COPIA_DELANTE.sub("", s)))
    return [p for p in palabras(s) if p not in ("logo", "logos", "logotipo")]


def sin_nexos(lista):
    """Quita «de», «la», «y»… y unifica las equivalencias («Gran Canaria» = «GC»)."""
    lista = [p for p in lista if p not in NEXOS]
    for largo, corto in EQUIVALENCIAS:
        i = 0
        while i <= len(lista) - len(largo):
            if tuple(lista[i:i + len(largo)]) == largo:
                lista[i:i + len(largo)] = [corto]
            i += 1
    return lista


def tramos(lista):
    """Palabras seguidas pegadas entre sí: «TRIB-Arte» también es «Tribarte»."""
    salida = {}
    for i in range(len(lista)):
        for j in range(i + 1, min(len(lista), i + 5) + 1):
            salida.setdefault("".join(lista[i:j]), set()).update(lista[i:j])
    return salida


def ids_repetidos(features):
    """ID que llevan entidades distintas: pasa al duplicar una fila de la hoja y no cambiarlo.

    Los logos se guardan por ID, así que una enseñaría el de la otra.
    """
    nombres = defaultdict(set)
    for f in features:
        p = f["properties"]
        nombres[p.get("id")].add(" ".join(palabras(p.get("name"))))
    return {ident for ident, distintos in nombres.items() if len(distintos) > 1}


def agrupar(features):
    """Una entrada por nombre. Las filas que se llaman igual comparten logo."""
    grupos, repetidos = {}, ids_repetidos(features)
    for f in features:
        p = f["properties"]
        todas = palabras(p.get("name"))
        if not todas:
            continue
        clave = " ".join(todas)
        if clave not in grupos:
            utiles = sin_nexos(todas)
            grupos[clave] = Grupo(
                p["name"].strip(), clave, [], utiles, {**tramos(todas), **tramos(utiles)})
        ident = str(p.get("id") or "")
        if ID_SEGURO.fullmatch(ident) and ident not in repetidos and ident not in grupos[clave].ids:
            grupos[clave].ids.append(ident)
    return list(grupos.values())


def lugares(features):
    """Islas, provincias y municipios de los datos: sirven para distinguir, no para nombrar."""
    salida = {"canarias", "canaria", "gc"}
    for f in features:
        for campo in ("municipality", "island", "province"):
            salida.update(sin_nexos(palabras(f["properties"].get(campo))))
    return salida


def senala(lista, sitios):
    """¿Hay algo en estas palabras que identifique a una entidad concreta?"""
    propias = [p for p in lista if p not in sitios and len(p) > 2 and not p.isdigit()]
    if any(p not in GENERICAS and p not in PAISES and p not in FORMA for p in propias):
        return True
    return len(propias) > 1 and any(p in PAISES for p in propias)


def parecido(a, b):
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def emparejar(nombre, grupos, sitios):
    """De quién es un archivo: (grupo, None, []) o (None, motivo, nombres posibles)."""
    todas = palabras_archivo(nombre)
    utiles = sin_nexos(todas)
    nucleo = [p for p in utiles if p not in FORMA]
    pegado = "".join(nucleo)

    # 1) El nombre completo. Manda aunque sea parte de otro más largo: «Asociación
    #    Solidaria Mundo Nuevo» no es la de Gran Canaria. Sin las palabritas de
    #    delante, por «Logo de la Asociación…».
    completos = {"".join(todas), "".join(dropwhile(NEXOS.__contains__, todas))}
    for g in grupos:
        if g.clave.replace(" ", "") in completos:
            return g, None, []

    # 2) Un trozo del nombre, si solo cabe en una. La forma jurídica no cuenta
    #    para elegir, pero una fundación no es la asociación que se llama igual.
    posibles = [g for g in grupos
                if nucleo and (set(nucleo) <= set(g.utiles) or pegado in g.tramos)]
    if len(posibles) == 1:
        g = posibles[0]
        dicho = nucleo if set(nucleo) <= set(g.utiles) else g.tramos[pegado]
        propio = {p for p in g.utiles if p not in FORMA and p not in sitios}
        es_todo = propio and propio == {p for p in dicho if p not in sitios}
        suyo, mio = TIPOS & set(g.utiles), TIPOS & set(utiles)
        if (not suyo or mio <= suyo) and (es_todo or senala(dicho, sitios)):
            return g, None, []

    def sin_sitios(lista):
        return " ".join(p for p in lista if p not in FORMA and p not in sitios)

    texto = sin_sitios(utiles)
    if posibles:
        posibles.sort(key=lambda g: (-parecido(texto, sin_sitios(g.utiles)), g.nombre))
        return None, "dudoso", [g.nombre for g in posibles[:8]]

    # 3) Nada. Se proponen las que se parecen, por si es una errata.
    cercanos = []
    for g in grupos:
        comunes = sum(p in g.utiles and senala([p], sitios) for p in nucleo)
        nota = parecido(texto, sin_sitios(g.utiles)) if texto else 0
        if comunes or nota >= 0.7:
            cercanos.append((-comunes, -nota, g.nombre))
    return None, "desconocido", [n for _, _, n in sorted(cercanos)[:4]]


# ─── Imágenes ───────────────────────────────────────────────────────────────

class Descartada(Exception):
    """La imagen no se puede usar. El motivo es el estado que verá el equipo."""


def formato_valido(archivo):
    """SVG, PDF y HEIC piden librerías aparte: se pide una captura y listo."""
    if not archivo.get("md5Checksum"):
        return False  # documentos de Google y accesos directos
    if re.search(r"\.(?:svg|pdf|hei[cf]|tiff?|ai|eps|psd)\s*$", archivo["name"].lower()):
        return False
    return bool(re.fullmatch(r"application/octet-stream|image/(?:png|p?jpe?g|webp|gif|(?:x-ms-)?bmp|avif)",
                             archivo.get("mimeType", "")))


def recortar(im):
    """Quita el margen vacío, que en un hueco de 44 px se come el logo.

    Solo si es transparente o blanco de esquina a esquina. Un fondo de color
    suele ser parte del diseño y no se toca.
    """
    from PIL import Image, ImageChops
    alfa = im.getchannel("A")
    if alfa.getextrema()[0] < 255:
        caja = alfa.point(lambda v: 255 if v > 8 else 0).getbbox()
    else:
        x, y = im.width - 1, im.height - 1
        if any(min(im.getpixel(p)[:3]) < 245 for p in ((0, 0), (x, 0), (0, y), (x, y))):
            return im
        rgb = im.convert("RGB")
        bandas = ImageChops.difference(rgb, Image.new("RGB", im.size, "white")).split()
        tinta = ImageChops.lighter(ImageChops.lighter(bandas[0], bandas[1]), bandas[2])
        caja = tinta.point(lambda v: 255 if v > 14 else 0).getbbox()
    if not caja:
        raise Descartada("vacia")
    aire = round(max(caja[2] - caja[0], caja[3] - caja[1]) * 0.04)
    return im.crop((max(caja[0] - aire, 0), max(caja[1] - aire, 0),
                    min(caja[2] + aire, im.width), min(caja[3] + aire, im.height)))


def convertir(datos):
    """Bytes de una imagen → PNG de 256 px de lado como mucho, sin metadatos."""
    from PIL import Image, ImageChops, ImageOps
    try:
        with Image.open(io.BytesIO(datos), formats=FORMATOS) as im:
            if im.width * im.height > MAX_PIXELES:
                raise Descartada("grande")
            im.draft(None, (LADO * 8, LADO * 8))  # una foto de móvil no hace falta abrirla entera
            im = ImageOps.exif_transpose(im)
            if im.mode.startswith("I"):  # PNG de 16 bits en gris
                im = im.convert("I").point(lambda v: v / 256).convert("L")
            im = im.convert("RGBA")
            im.thumbnail((LADO * 8, LADO * 8))
            im = recortar(im)
            im.thumbnail((LADO, LADO), Image.Resampling.LANCZOS)

            # El mapa pinta los logos sobre blanco: uno blanco no se vería.
            sobre_blanco = Image.new("RGBA", im.size, "white")
            sobre_blanco.alpha_composite(im)
            r, g, b, _ = sobre_blanco.split()
            if ImageChops.darker(ImageChops.darker(r, g), b).getextrema()[0] > 230:
                raise Descartada("blanca")

            if im.getchannel("A").getextrema()[0] == 255:
                im = im.convert("RGB")
            im.info = {}  # fuera perfiles y datos de la cámara
            salida = io.BytesIO()
            im.save(salida, "PNG", optimize=True)
            return salida.getvalue()
    except Descartada:
        raise
    except Image.DecompressionBombError:
        raise Descartada("grande")
    except Exception:  # un archivo roto puede fallar de mil maneras
        raise Descartada("ilegible")


# ─── Drive ──────────────────────────────────────────────────────────────────

class DriveRaro(Exception):
    """Drive responde, pero lo que dice no es de fiar."""


def codigo_http(error):
    """El 403, 404… de un fallo de la API; 0 si no llegó a haber respuesta."""
    return int(getattr(getattr(error, "resp", None), "status", None) or 0)


class Drive:
    def __init__(self, servicio, carpeta):
        self.api = servicio.files()
        self.carpeta = carpeta

    def listar(self):
        """Archivos y subcarpetas sueltos en la carpeta, sin entrar en ellas."""
        info = self.api.get(fileId=self.carpeta, fields="mimeType,trashed,driveId",
                            supportsAllDrives=True).execute(num_retries=REINTENTOS)
        if info.get("trashed") or info.get("mimeType") != CARPETA:
            raise DriveRaro("la carpeta de logos está en la papelera o ya no es una carpeta")
        consulta = {
            "q": f"'{self.carpeta}' in parents and trashed = false",
            "fields": ("nextPageToken,incompleteSearch,files(id,name,mimeType,md5Checksum,"
                       "createdTime,modifiedTime,size)"),
            "pageSize": 1000,
            "supportsAllDrives": True,
            "includeItemsFromAllDrives": True,
        }
        if info.get("driveId"):
            consulta.update(corpora="drive", driveId=info["driveId"])
        archivos, pagina = {}, None
        while True:
            r = self.api.list(**consulta, pageToken=pagina).execute(num_retries=REINTENTOS)
            if r.get("incompleteSearch"):
                raise DriveRaro("Drive ha devuelto una lista incompleta")
            archivos.update((a["id"], a) for a in r.get("files", []))
            pagina = r.get("nextPageToken")
            if not pagina:
                return list(archivos.values())

    def sigue(self, ident):
        """¿El archivo sigue en la carpeta, aunque no salga en la lista?"""
        try:
            a = self.api.get(fileId=ident, fields="trashed,parents",
                             supportsAllDrives=True).execute(num_retries=REINTENTOS)
        except Exception as e:
            if codigo_http(e) == 404:
                return False
            raise
        return not a.get("trashed") and self.carpeta in a.get("parents", [])

    def descargar(self, ident):
        return self.api.get_media(fileId=ident, supportsAllDrives=True).execute(num_retries=2)


def conectar():
    clave = os.environ.get("GCP_SA_KEY", "").strip()
    carpeta = os.environ.get("LOGOS_FOLDER_ID", "").strip()
    if not clave or not carpeta:
        raise DriveRaro("faltan GCP_SA_KEY o LOGOS_FOLDER_ID")
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_info(
        json.loads(clave), scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return Drive(build("drive", "v3", credentials=creds, cache_discovery=False), carpeta)


# ─── El recorrido ───────────────────────────────────────────────────────────

def avisar(texto):
    # Los nombres los escribe cualquiera: un salto de línea abriría otra orden.
    texto = texto.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::warning::{texto}")


def leer_guardado(raiz):
    try:
        with open(os.path.join(raiz, "logos.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        archivos = [a for a in d["archivos"] if isinstance(a, dict) and a.get("id") and a.get("estado")]
        return {"receta": d.get("receta"), "archivos": archivos}
    except (OSError, ValueError, KeyError, TypeError):
        return {"receta": None, "archivos": []}  # primera vez o archivo ilegible


def en_disco(raiz):
    """Los logos publicados: {id de la entidad: nombre del PNG}."""
    try:
        nombres = sorted(os.listdir(os.path.join(raiz, "logos")))
    except OSError:
        return {}
    casan = [(PNG_PUBLICADO.fullmatch(n), n) for n in nombres]
    return {m.group(1): n for m, n in casan if m}


def comprobar_bajada(antes, ahora, drive, maximo_pct):
    """Se planta si de golpe faltan de la carpeta muchos de los logos publicados.

    Es más fácil que sea un error (alguien la vació, Drive respondió a medias)
    que una limpieza. Quitar uno, dos o tres logos sí es normal aunque no quede
    ninguno: en ese caso se le pregunta a Drive por cada uno.

    Los archivos que no ponían ningún logo no cuentan: borrarlos es justo lo que
    pide logos.html. Y los que llegan nuevos compensan a los que faltan, que al
    borrar uno y volver a subirlo Drive le da otro ID.
    """
    con_logo = {a["id"] for a in antes if a["estado"] in ("publicado", "pendiente")}
    presentes = {a["id"] for a in ahora}
    idos = con_logo - presentes
    faltan = len(idos) - len(presentes - {a["id"] for a in antes})
    if faltan <= 0 or maximo_pct >= 100:
        return
    if ahora and (faltan <= BAJAS_COMPROBABLES or faltan * 100 <= len(con_logo) * maximo_pct):
        return
    if len(idos) > BAJAS_COMPROBABLES or any(drive.sigue(i) for i in idos):
        raise DriveRaro(f"faltan de la carpeta {len(idos)} de los {len(con_logo)} logos publicados. Si es a "
                        f"propósito, relanzar el workflow a mano con BAJADA_MAXIMA_PCT a 100")


def preparar(features, drive, guardado, raiz, maximo_pct=50.0):
    """Decide qué logo lleva cada entidad. No escribe nada.

    Devuelve ({id: nombre del PNG}, {nombre del PNG: bytes nuevos}, fichas), con
    una ficha por archivo de la carpeta.
    """
    import PIL  # noqa: F401  si falta, que sea un fallo general y no 200 imágenes «rotas»

    listado = drive.listar()
    comprobar_bajada(guardado["archivos"], [a for a in listado if a["mimeType"] != CARPETA],
                     drive, maximo_pct)

    disco = en_disco(raiz)
    por_huella = {n[-14:-4]: n for n in disco.values()}
    ya_vistas = ({a["md5"]: a for a in guardado["archivos"] if a.get("md5")}
                 if guardado["receta"] == RECETA else {})
    grupos, sitios = agrupar(features), lugares(features)
    logos, nuevos, fichas = {}, {}, []
    tope, fallos = time.monotonic() + MAX_SEGUNDOS, 0

    def apuntar(archivo, estado, **mas):
        nombre = unicodedata.normalize("NFC", archivo["name"])
        fichas.append({"id": archivo["id"], "nombre": nombre, "estado": estado, **mas})

    def obtener(archivo):
        """(estado, png). Solo descarga si el contenido no se había visto ya."""
        nonlocal fallos
        previa = ya_vistas.get(archivo["md5Checksum"])
        if previa and previa["estado"] == "publicado" and previa.get("huella") in por_huella:
            with open(os.path.join(raiz, "logos", por_huella[previa["huella"]]), "rb") as fh:
                return "publicado", fh.read()
        if previa and previa["estado"] != "publicado":
            return previa["estado"], None
        if int(archivo.get("size") or 0) > MAX_BYTES:
            return "grande", None
        if fallos >= MAX_FALLOS_SEGUIDOS or time.monotonic() > tope:
            return "pendiente", None
        try:
            datos = drive.descargar(archivo["id"])
            if hashlib.md5(datos).hexdigest() != archivo["md5Checksum"]:
                raise DriveRaro("ha llegado distinto de como está en Drive")
        except Exception as e:
            # Un 403 o un 404 es cosa de ese archivo, no de que Drive esté caído.
            if codigo_http(e) not in (403, 404):
                fallos += 1
            avisar(f"No se pudo bajar «{archivo['name']}» ({type(e).__name__}: {str(e)[:200]}). "
                   f"Se reintenta en la próxima ejecución.")
            return "pendiente", None
        fallos = 0
        try:
            return "publicado", convertir(datos)
        except Descartada as e:
            return str(e), None

    candidatos = defaultdict(list)
    for a in listado:
        if a["mimeType"] == CARPETA:
            apuntar(a, "carpeta")
        elif not formato_valido(a):
            apuntar(a, "formato")
        else:
            grupo, motivo, opciones = emparejar(a["name"], grupos, sitios)
            if not grupo:
                apuntar(a, motivo, opciones=opciones)
            elif not grupo.ids:
                apuntar(a, "sin_id", entidad=grupo.nombre)
            else:
                candidatos[grupo.nombre].append((grupo, a))

    for nombre, lista in sorted(candidatos.items()):
        # Gana el más reciente. Al subir un archivo, Drive puede conservar la
        # fecha que tenía en el ordenador, así que cuenta también la de subida.
        lista.sort(key=lambda ga: (max(ga[1].get("createdTime", ""), ga[1].get("modifiedTime", "")),
                                   ga[1]["name"], ga[1]["id"]), reverse=True)
        elegido = None
        for grupo, a in lista:
            if elegido:
                apuntar(a, "repetido", entidad=nombre, gana=elegido)
                continue
            estado, png = obtener(a)
            if estado == "publicado":
                huella = hashlib.sha256(png).hexdigest()[:10]
                for ident in grupo.ids:
                    logos[ident] = f"{ident}-{huella}.png"
                    if disco.get(ident) != logos[ident]:
                        nuevos[logos[ident]] = png
                apuntar(a, estado, entidad=nombre, md5=a["md5Checksum"], huella=huella)
                elegido = a["name"]
            elif estado == "pendiente":
                apuntar(a, estado, entidad=nombre)
                # Mientras tanto, el que hubiera. Si no había, a ver el siguiente.
                viejos = {i: disco[i] for i in grupo.ids if i in disco}
                if viejos:
                    logos.update(viejos)
                    elegido = a["name"]
            else:
                apuntar(a, estado, entidad=nombre, md5=a["md5Checksum"])

    fichas.sort(key=lambda a: (palabras(a["nombre"]), a["nombre"], a["id"]))
    return logos, nuevos, fichas


def poner_logos(features, logos):
    repetidos = ids_repetidos(features)
    for f in features:
        p = f["properties"]
        p.pop("logo_file", None)
        if p.get("id") in logos and p["id"] not in repetidos:
            p["logo_file"] = "logos/" + logos[p["id"]]


def escribir_json(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False, indent=1)
        fh.write("\n")


AVISOS = {
    "dudoso": "puede ser de varias entidades o el nombre se queda corto",
    "desconocido": "no se sabe de qué entidad es",
    "sin_id": "su entidad no tiene un ID válido en el Sheet o lo comparte con otra",
    "formato": "ese formato no vale, hay que pasarlo a PNG o JPG",
    "ilegible": "está dañado o no es una imagen",
    "grande": "es demasiado grande",
    "blanca": "es un logo blanco y en el mapa no se vería",
    "vacia": "la imagen está vacía",
    "repetido": "hay otro más reciente de la misma entidad",
    "carpeta": "es una subcarpeta y no se mira dentro",
}


def main(argv=None, drive=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("geojson", nargs="?", default="entities.geojson")
    args = ap.parse_args(argv)
    raiz = os.path.dirname(os.path.abspath(args.geojson))

    with open(args.geojson, encoding="utf-8") as fh:
        datos = json.load(fh)
    features = datos["features"]

    try:
        logos, nuevos, fichas = preparar(
            features, drive or conectar(), leer_guardado(raiz), raiz,
            float(os.environ.get("BAJADA_MAXIMA_PCT", "50")))
    except Exception as e:
        # El geojson viene recién hecho del Sheet, sin logos: hay que volver a
        # poner los publicados o desaparecerían del mapa.
        avisar(f"No se han podido actualizar los logos ({type(e).__name__}: {str(e)[:300]}). "
               f"Se dejan los que ya estaban publicados.")
        poner_logos(features, en_disco(raiz))
        escribir_json(args.geojson, datos)
        return 0

    carpeta = os.path.join(raiz, "logos")
    os.makedirs(carpeta, exist_ok=True)
    for nombre, png in nuevos.items():
        with open(os.path.join(carpeta, nombre), "wb") as fh:
            fh.write(png)
    escribir_json(os.path.join(raiz, "logos.json"), {"receta": RECETA, "archivos": fichas})
    poner_logos(features, logos)
    escribir_json(args.geojson, datos)

    # Se borra lo último: si algo falla antes, los de siempre siguen ahí.
    usados = set(logos.values())
    sobran = [n for n in os.listdir(carpeta) if PNG_PUBLICADO.fullmatch(n) and n not in usados]
    for nombre in sobran:
        os.remove(os.path.join(carpeta, nombre))

    print(f"{len(fichas)} archivos en la carpeta, {len(logos)} entidades con logo propio "
          f"({len(nuevos)} nuevos o cambiados, {len(sobran)} retirados).")
    for a in fichas:
        if a["estado"] in AVISOS:
            extra = f" ¿{', '.join(a['opciones'])}?" if a.get("opciones") else ""
            avisar(f"«{a['nombre']}»: {AVISOS[a['estado']]}.{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
