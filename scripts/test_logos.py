#!/usr/bin/env python3
"""Pruebas de scripts/logos.py con un Drive de mentira.

Uso:
    python3 -m unittest discover -s scripts -p 'test_*.py'
"""

import contextlib
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import logos as L  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

GEOJSON_REAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "entities.geojson")

# Nombres de verdad, con los que más se parecen entre sí.
NOMBRES = [
    ("Asociación Mojo de Caña", "Las Palmas de Gran Canaria"),
    ("Asociación Accem", "San Cristóbal de La Laguna"),
    ("Asocación Afedes", "Icod de los Vinos"),
    ("Asociación mentorDay", ""),
    ("Asociación Bienestar Ambiental \"ABIA\"", "San Cristóbal de La Laguna"),
    ("Asociación Opción 3 Canarias", "San Cristóbal de La Laguna"),
    ("Asociación para la Promoción del Empleo y la Cohesión Social \"CREATIVA\"", "San Cristóbal de La Laguna"),
    ("Asociación de Moda Senegal Canarias Matices", "Alajeró"),
    ("Asociación Casa Honduras en Canarias", "Las Palmas de Gran Canaria"),
    ("Asociación + Familia", "Arrecife"),
    ("Asociación Asociación de la Familia Canaria (AFAMCA)", "Santa Cruz de Tenerife"),
    ("Asociación Asociación de la Familia Canaria (AFAMCA) - Tenerife", "San Cristóbal de La Laguna"),
    ("Asociación Solidaria Mundo Nuevo", "San Cristóbal de La Laguna"),
    ("Asociación Solidaria Mundo Nuevo GC", "Las Palmas de Gran Canaria"),
    ("Asociación de Malienses en Canarias", "Santa Cruz de Tenerife"),
    ("Asociación de Malienses en Canarias BENKADY", "Las Palmas de Gran Canaria"),
    ("Asociación Canaria de mediadores/mediadoras interculturales Acamei", "Las Palmas de Gran Canaria"),
    ("ASOCIACIÓN IN GÉNERO", "Santa Cruz de Tenerife"),
    ("ASOCIACIÓN IN GÉNERO", "Telde"),
    ("Comisión Española de Ayuda al Refugiado en Canarias (CEAR)", "Santa Cruz de Tenerife"),
    ("Comunidad Baha'í de La Laguna", "San Cristóbal de La Laguna"),
    ("Comunidad Baha'í del Puerto de La Cruz", "Puerto de la Cruz"),
    ("Comunidad Bahá'í de Canarias", "Las Palmas de Gran Canaria"),
    ("Comunidad Bahá'í de La Laguna", "San Cristóbal de La Laguna"),
    ("Comunidad Bahá'í de las Islas Canarias", "Las Palmas de Gran Canaria"),
    ("Cruz Roja Asamblea Insular de El Hierro", ""),
    ("Cruz Roja Asamblea Insular de La Palma", "Los Llanos de Aridane"),
    ("Cruz Roja Española - Asamblea Insular Fuerteventura", "Puerto del Rosario"),
    ("Cruz Roja Oficina Provincial Santa Cruz de Tenerife", "Santa Cruz de Tenerife"),
    ("Danzarte Canarias", "Santa Cruz de Tenerife"),
    ("Danzarte Canarias", "Santa Cruz de Tenerife"),
    ("Federación de Asociaciones de Mujeres Arena y Laurisilva", "Santa Cruz de Tenerife"),
    ("Federación de Asociaciones de Mujeres Arena y Laurisilva", "Santa Cruz de Tenerife"),
    ("Federación de Asociaciones de Mujeres Arena y Laurisilva", "Puerto del Rosario"),
    ("Fundación Canaria Farrah", "Las Palmas de Gran Canaria"),
    ("Fundación Canaria Farrah para la Cooperación y el Desarrollo Sostenible", "Las Palmas de Gran Canaria"),
    ("Fundación ECCA SOCIAL", "Las Palmas de Gran Canaria"),
    ("Radio Ecca, Fundación Canaria (ecca.edu)", "Las Palmas de Gran Canaria"),
    ("Médicos del Mundo | Delegación de Canarias GC", "Las Palmas de Gran Canaria"),
    ("Médicos del Mundo | Delegación de Canarias Tenerife", "Santa Cruz de Tenerife"),
    ("Universidad de La Laguna - Centro de Estudios Africanos", "San Cristóbal de La Laguna"),
    ("Universidad de La Laguna - Observatorio de la Inmigración de Tenerife", "San Cristóbal de La Laguna"),
]


def entidades(nombres=NOMBRES):
    return [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-16.3, 28.5]},
             "properties": {"id": f"ent-{i:02d}", "name": n, "municipality": m, "island": "",
                            "province": "", "logo": f"antiguo-{i}" if i % 2 else ""}}
            for i, (n, m) in enumerate(nombres)]


def ids_de(nombre):
    return [f"ent-{i:02d}" for i, (n, _) in enumerate(NOMBRES) if n == nombre]


def nombre_copiado(nombre):
    """Lo que copia el botón «Copiar nombre» de logos.html: sin lo que Windows no admite."""
    s = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|]+', " ", nombre)).strip()
    return re.sub(r"\.+$", "", s)


def imagen(formato="PNG", tam=(600, 300), fondo=(0, 0, 0, 0), color=(13, 78, 71, 255), **mas):
    im = Image.new("RGBA", tam, fondo)
    ancho, alto = tam
    ImageDraw.Draw(im).rectangle((ancho // 4, alto // 4, ancho * 3 // 4, alto * 3 // 4), fill=color)
    if formato == "JPEG":
        im = im.convert("RGB")
    b = io.BytesIO()
    im.save(b, formato, **mas)
    return b.getvalue()


BLANCO = (255, 255, 255, 255)


def abrir(png):
    im = Image.open(io.BytesIO(png))
    im.load()
    return im


class DriveFalso:
    """Una carpeta en memoria. Cuenta las descargas y sabe romperse."""

    def __init__(self):
        self.archivos, self.contenido = {}, {}
        self.bajados, self.reloj = [], 0
        self.caido = self.lista_vacia = False
        self.no_baja = set()

    def poner(self, nombre, datos=None, tipo="image/png", ident=None, cuando=None):
        self.reloj += 1
        ident = ident or f"drive-{self.reloj}"
        a = {"id": ident, "name": nombre, "mimeType": tipo,
             "createdTime": cuando or f"2026-12-22T10:00:{self.reloj:02d}.000Z",
             "modifiedTime": cuando or f"2026-12-22T10:00:{self.reloj:02d}.000Z"}
        if datos is not None:
            a.update(md5Checksum=hashlib.md5(datos).hexdigest(), size=str(len(datos)))
        self.archivos[ident], self.contenido[ident] = a, datos
        return ident

    def quitar(self, ident):
        del self.archivos[ident]

    def listar(self):
        if self.caido:
            raise ConnectionError("503")
        return [] if self.lista_vacia else [dict(a) for a in self.archivos.values()]

    def sigue(self, ident):
        return ident in self.archivos

    def descargar(self, ident):
        self.bajados.append(ident)
        if ident in self.no_baja:
            raise TimeoutError("sin respuesta")
        return self.contenido[ident]


class Nombres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fs = entidades()
        cls.grupos, cls.sitios = L.agrupar(cls.fs), L.lugares(cls.fs)

    def de_quien(self, archivo):
        return L.emparejar(archivo, self.grupos, self.sitios)

    def es(self, archivo, nombre):
        grupo, _, opciones = self.de_quien(archivo)
        self.assertIsNotNone(grupo, f"{archivo}: sin pareja, opciones {opciones}")
        self.assertEqual(grupo.clave, " ".join(L.palabras(nombre)), archivo)

    def duda(self, archivo, motivo="dudoso"):
        grupo, dado, opciones = self.de_quien(archivo)
        self.assertIsNone(grupo, f"{archivo} se ha puesto a {grupo and grupo.nombre}")
        self.assertEqual(dado, motivo, archivo)
        return opciones

    def test_perdona_como_se_escribe(self):
        for archivo in ("Asociación Mojo de Caña.png", "ASOCIACION MOJO DE CANA.PNG",
                        unicodedata.normalize("NFD", "Asociación Mojo de Caña.png"),
                        "asociacion_mojo_de_caña.jpg", "asociación-mojo-de-caña.webp",
                        "Asociación  Mojo  de  Caña .png", "Asociación Mojo de Caña.png.png",
                        "Asociación Mojo de Caña.JPG.png", "Logo Asociación Mojo de Caña.png",
                        "Logo de la Asociación Mojo de Caña.png", "Asociación Mojo de Caña - logo.png",
                        "Copia de Asociación Mojo de Caña.png", "Asociación Mojo de Caña (1).png",
                        "Copia de Copia de Logo Asociación Mojo de Caña (2) (1).png",
                        "Asociación Mojo de Caña - copia (3).png", "Mojo de Caña.png",
                        "MojoDeCaña.png", "Mojo de Caña"):
            self.es(archivo, "Asociación Mojo de Caña")

    def test_nombre_parcial(self):
        for archivo, nombre in (
                ("Accem.png", "Asociación Accem"),
                ("CEAR.png", "Comisión Española de Ayuda al Refugiado en Canarias (CEAR)"),
                ("Creativa.png", 'Asociación para la Promoción del Empleo y la Cohesión Social "CREATIVA"'),
                ("Radio Ecca.png", "Radio Ecca, Fundación Canaria (ecca.edu)"),
                ("Ecca Social.png", "Fundación ECCA SOCIAL"),
                ("Cruz Roja La Palma.png", "Cruz Roja Asamblea Insular de La Palma"),
                ("Cruz Roja Española Tenerife.png", "Cruz Roja Oficina Provincial Santa Cruz de Tenerife"),
                ("Bahai Puerto de la Cruz.png", "Comunidad Baha'í del Puerto de La Cruz"),
                ("Mundo Nuevo Gran Canaria.png", "Asociación Solidaria Mundo Nuevo GC"),
                ("Médicos del Mundo Gran Canaria.png", "Médicos del Mundo | Delegación de Canarias GC"),
                ("Afamca Tenerife.png", "Asociación Asociación de la Familia Canaria (AFAMCA) - Tenerife"),
                ("Casa Honduras.png", "Asociación Casa Honduras en Canarias"),
                ("Mentor Day.png", "Asociación mentorDay"),
                ("Asociación Afedes.png", "Asocación Afedes"),
                ("In Género.png", "ASOCIACIÓN IN GÉNERO")):
            self.es(archivo, nombre)

    def test_el_completo_manda_sobre_el_que_lo_contiene(self):
        self.es("Asociación de Malienses en Canarias.png", "Asociación de Malienses en Canarias")
        self.es("Fundación Canaria Farrah.png", "Fundación Canaria Farrah")
        self.es("Asociación Solidaria Mundo Nuevo.png", "Asociación Solidaria Mundo Nuevo")

    def test_ante_la_duda_no(self):
        for archivo, cuantas in (("Cruz Roja.png", 4), ("Cruz Roja Española.png", 4), ("Bahá'í.png", 4),
                                 ("Bahai Canarias.png", 2), ("Ecca.png", 2), ("Fundación Ecca.png", 2),
                                 ("Fundación Ecca Canaria.png", 2), ("Farrah.png", 2), ("Mundo Nuevo.png", 2),
                                 ("Malienses en Canarias.png", 2), ("Médicos del Mundo.png", 2),
                                 ("Afamca.png", 2), ("Asociación de la Familia.png", 3), ("ULL.png", 2),
                                 ("Universidad de La Laguna.png", 2)):
            self.assertEqual(len(self.duda(archivo)), cuantas, archivo)

    def test_palabras_que_no_senalan_a_nadie(self):
        for archivo in ("Empleo.png", "Senegal.png", "Senegal Canarias.png", "Honduras.png", "3.png",
                        "Tenerife.png", "Puerto de la Cruz.png"):
            self.duda(archivo)
        for archivo in ("logo.png", "Logo (1).png", "Asociación.png", ".png", "IMG_2034.JPG", "1.png",
                        "Captura de pantalla 2026-12-22 a las 10.33.12.png", "Gobierno de Canarias.png"):
            self.assertEqual(self.duda(archivo, "desconocido"), [], archivo)

    def test_una_fundacion_no_es_la_asociacion(self):
        self.assertEqual(self.duda("Fundación Accem.png"), ["Asociación Accem"])

    def test_propone_si_hay_errata(self):
        self.assertEqual(self.duda("Asociacion Acem.png", "desconocido"), ["Asociación Accem"])

    def test_nombres_iguales_van_juntos(self):
        por_clave = {g.clave: g.ids for g in self.grupos}
        self.assertEqual(por_clave["asociacion in genero"], ids_de("ASOCIACIÓN IN GÉNERO"))
        self.assertEqual(len(por_clave["federacion de asociaciones de mujeres arena y laurisilva"]), 3)
        self.assertEqual(len(por_clave["comunidad bahai de la laguna"]), 2)

    def test_con_todas_las_entidades_publicadas(self):
        """Con el nombre entero siempre acierta; con cualquier trozo, acierta o se calla."""
        with open(GEOJSON_REAL, encoding="utf-8") as fh:
            fs = json.load(fh)["features"]
        grupos, sitios = L.agrupar(fs), L.lugares(fs)
        for g in grupos:
            for archivo in (g.nombre + ".png", nombre_copiado(g.nombre) + ".jpg",
                            unicodedata.normalize("NFD", g.nombre.upper()) + ".PNG",
                            "logo_" + g.nombre.replace(" ", "_") + " (1).png"):
                self.assertIs(L.emparejar(archivo, grupos, sitios)[0], g, archivo)
            trozos = g.nombre.split()
            for i in range(len(trozos)):
                for j in range(i + 1, len(trozos) + 1):
                    trozo = " ".join(trozos[i:j])
                    otro = L.emparejar(trozo + ".png", grupos, sitios)[0]
                    if otro and otro is not g:
                        self.assertEqual(otro.clave, " ".join(L.palabras(trozo)))


class Imagenes(unittest.TestCase):
    def test_png_transparente(self):
        im = abrir(L.convertir(imagen()))
        self.assertEqual((im.format, im.mode, max(im.size)), ("PNG", "RGBA", 256))
        self.assertEqual(im.getpixel((0, 0))[3], 0)
        self.assertAlmostEqual(im.width / im.height, 2, delta=0.15)  # sin margen y sin deformar

    def test_jpg_de_movil_girado_y_sin_datos(self):
        exif = Image.Exif()
        exif[0x0112], exif[0x010F] = 6, "Marca del móvil"
        png = L.convertir(imagen("JPEG", (1600, 800), BLANCO, exif=exif))
        im = abrir(png)
        self.assertGreater(im.height, im.width)
        self.assertEqual(dict(im.info), {})
        self.assertNotIn(b"Marca", png)

    def test_otros_formatos(self):
        for formato in ("WEBP", "GIF", "BMP"):
            im = abrir(L.convertir(imagen(formato, fondo=BLANCO)))
            self.assertEqual((im.format, im.width), ("PNG", 256), formato)

    def test_no_recorta_un_fondo_de_color(self):
        im = abrir(L.convertir(imagen(tam=(300, 300), fondo=(13, 78, 71, 255), color=BLANCO)))
        self.assertEqual(im.size, (256, 256))
        self.assertEqual(im.getpixel((0, 0)), (13, 78, 71))

    def test_no_recorta_un_diseno_a_sangre(self):
        im = Image.new("RGB", (400, 200), "white")
        ImageDraw.Draw(im).rectangle((0, 0, 150, 200), fill=(177, 82, 101))  # media imagen de color
        b = io.BytesIO()
        im.save(b, "PNG")
        self.assertEqual(abrir(L.convertir(b.getvalue())).size, (256, 128))

    def test_no_agranda(self):
        self.assertEqual(max(abrir(L.convertir(imagen(tam=(40, 40), fondo=(9, 9, 9, 255)))).size), 40)

    def test_las_que_no_valen(self):
        enorme = io.BytesIO()
        Image.new("1", (12000, 6000)).save(enorme, "PNG")
        for datos, motivo in ((imagen()[:200], "ilegible"), (b"", "ilegible"), (b"<html>", "ilegible"),
                              (enorme.getvalue(), "grande"), (imagen(color=BLANCO), "blanca"),
                              (imagen(color=(0, 0, 0, 0)), "vacia"),
                              (imagen("JPEG", fondo=BLANCO, color=BLANCO), "vacia")):
            with self.assertRaises(L.Descartada) as cm:
                L.convertir(datos)
            self.assertEqual(str(cm.exception), motivo)


class Peticion:
    def __init__(self, respuesta):
        self.respuesta = respuesta

    def execute(self, num_retries=0):
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


class ServicioFalso:
    """Lo justo de la API de Drive v3 para comprobar qué se le pide."""

    def __init__(self, fichas, paginas=()):
        self.fichas, self.paginas, self.pedidos = fichas, list(paginas), []

    def files(self):
        return self

    def get(self, **k):
        self.pedidos.append(k)
        return Peticion(self.fichas[k["fileId"]])

    def list(self, **k):
        self.pedidos.append(k)
        return Peticion(self.paginas[int(k["pageToken"] or 0)])


class ApiDeDrive(unittest.TestCase):
    CARPETA = {"mimeType": L.CARPETA, "trashed": False, "driveId": "unidad"}

    def test_lista_todas_las_paginas_de_la_unidad_compartida(self):
        s = ServicioFalso({"c": self.CARPETA},
                          [{"files": [{"id": "1"}, {"id": "2"}], "nextPageToken": "1"},
                           {"files": [{"id": "2"}, {"id": "3"}]}])
        self.assertEqual([a["id"] for a in L.Drive(s, "c").listar()], ["1", "2", "3"])
        for k in s.pedidos:
            self.assertTrue(k["supportsAllDrives"])
        self.assertEqual(s.pedidos[1]["q"], "'c' in parents and trashed = false")
        self.assertTrue(s.pedidos[1]["includeItemsFromAllDrives"])
        self.assertEqual((s.pedidos[1]["corpora"], s.pedidos[1]["driveId"]), ("drive", "unidad"))

    def test_no_se_fia_de_una_lista_a_medias(self):
        for ficha, pagina in (({**self.CARPETA, "trashed": True}, {"files": []}),
                              (self.CARPETA, {"files": [], "incompleteSearch": True})):
            with self.assertRaises(L.DriveRaro):
                L.Drive(ServicioFalso({"c": ficha}, [pagina]), "c").listar()

    def test_sigue(self):
        perdido = Exception("404")
        perdido.resp = type("Resp", (), {"status": 404})()
        s = ServicioFalso({"a": {"trashed": False, "parents": ["c"]}, "b": {"trashed": True, "parents": ["c"]},
                           "m": {"trashed": False, "parents": ["otra"]}, "x": perdido, "y": TimeoutError()})
        d = L.Drive(s, "c")
        self.assertEqual([d.sigue(i) for i in "abmx"], [True, False, False, False])
        with self.assertRaises(TimeoutError):
            d.sigue("y")


class Recorrido(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz, self.drive = tmp.name, DriveFalso()
        self.geojson = os.path.join(self.raiz, "entities.geojson")

    def sync(self, features=None):
        """Como el workflow: geojson recién hecho del Sheet, sin logos, y detrás el script."""
        L.escribir_json(self.geojson, {"type": "FeatureCollection", "features": features or entidades()})
        self.drive.bajados.clear()
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            self.assertEqual(L.main([self.geojson], self.drive), 0)
        return salida.getvalue()

    def foto(self):
        """Todos los archivos publicados con su contenido."""
        todo = {}
        for carpeta, _, nombres in os.walk(self.raiz):
            for n in nombres:
                ruta = os.path.join(carpeta, n)
                with open(ruta, "rb") as fh:
                    todo[os.path.relpath(ruta, self.raiz)] = fh.read()
        return todo

    def props(self, ident):
        with open(self.geojson, encoding="utf-8") as fh:
            return next(f["properties"] for f in json.load(fh)["features"] if f["properties"]["id"] == ident)

    def fichas(self):
        with open(os.path.join(self.raiz, "logos.json"), encoding="utf-8") as fh:
            return {a["nombre"]: a for a in json.load(fh)["archivos"]}

    def pngs(self):
        return {n for n in self.foto() if n.startswith("logos" + os.sep)}

    def test_un_logo_de_principio_a_fin(self):
        self.drive.poner(unicodedata.normalize("NFD", "Asociación Accem.png"), imagen())
        self.sync()
        p = self.props("ent-01")
        self.assertRegex(p["logo_file"], r"^logos/ent-01-[0-9a-f]{10}\.png$")
        self.assertEqual(p["logo"], "antiguo-1")
        self.assertIn(p["logo_file"], self.foto())
        self.assertNotIn("logo_file", self.props("ent-00"))
        self.assertEqual(self.fichas()["Asociación Accem.png"]["estado"], "publicado")

    def test_sin_archivos_no_cambia_nada(self):
        L.escribir_json(self.geojson, {"type": "FeatureCollection", "features": entidades()})
        antes = self.foto()["entities.geojson"]
        self.sync()
        self.assertEqual(self.foto(), {"entities.geojson": antes,
                                       "logos.json": b'{\n "receta": 1,\n "archivos": []\n}\n'})

    def test_segunda_pasada_identica_y_sin_descargas(self):
        self.drive.poner("Accem.png", imagen())
        self.drive.poner("In Género.jpg", imagen("JPEG", fondo=BLANCO))
        self.drive.poner("Mojo de Caña.png", b"rota")
        self.drive.poner("Cruz Roja.png", imagen())
        self.drive.poner("CEAR.svg", b"<svg/>", "image/svg+xml")
        self.sync()
        antes = self.foto()
        self.assertEqual(len(self.drive.bajados), 3)
        self.sync()
        self.assertEqual(self.foto(), antes)
        self.assertEqual(self.drive.bajados, [])

    def test_el_mismo_nombre_vale_para_todas(self):
        self.drive.poner("Arena y Laurisilva.png", imagen())
        self.sync()
        ids = ids_de("Federación de Asociaciones de Mujeres Arena y Laurisilva")
        self.assertEqual(self.pngs(), {self.props(i)["logo_file"] for i in ids})
        self.assertEqual((len(ids), len(self.drive.bajados)), (3, 1))

    def test_cambiar_el_logo_cambia_el_archivo(self):
        i = self.drive.poner("Accem.png", imagen())
        self.sync()
        viejo = self.props("ent-01")["logo_file"]
        self.drive.poner("Accem.png", imagen(color=(245, 86, 84, 255)), ident=i)
        self.sync()
        nuevo = self.props("ent-01")["logo_file"]
        self.assertNotEqual(viejo, nuevo)
        self.assertEqual(self.pngs(), {nuevo})

    def test_quitarlo_devuelve_el_de_antes(self):
        i = self.drive.poner("Accem.png", imagen())
        self.drive.poner("CEAR.png", imagen())
        self.sync()
        self.drive.quitar(i)
        self.sync()
        self.assertNotIn("logo_file", self.props("ent-01"))
        self.assertEqual(self.props("ent-01")["logo"], "antiguo-1")
        self.assertEqual(len(self.pngs()), 1)

    def test_renombrar_no_vuelve_a_descargar(self):
        i = self.drive.poner("Accem.png", imagen())
        self.sync()
        self.drive.archivos[i]["name"] = "CEAR.png"
        self.sync()
        self.assertEqual(self.drive.bajados, [])
        self.assertNotIn("logo_file", self.props("ent-01"))
        self.assertEqual(self.pngs(), {self.props(ids_de(NOMBRES[19][0])[0])["logo_file"]})

    def test_gana_el_mas_reciente(self):
        self.drive.poner("Accem.png", imagen(), cuando="2026-12-22T12:00:00.000Z")
        self.drive.poner("Asociación Accem.jpg", imagen("JPEG", fondo=BLANCO), cuando="2026-12-20T12:00:00.000Z")
        salida = self.sync()
        f = self.fichas()
        self.assertEqual(f["Accem.png"]["estado"], "publicado")
        self.assertEqual((f["Asociación Accem.jpg"]["estado"], f["Asociación Accem.jpg"]["gana"]),
                         ("repetido", "Accem.png"))
        self.assertIn("::warning::«Asociación Accem.jpg»", salida)

    def test_si_el_reciente_esta_roto_vale_el_otro(self):
        self.drive.poner("Accem.png", imagen())
        self.drive.poner("Asociación Accem.png", b"rota")
        self.sync()
        self.assertEqual(self.fichas()["Asociación Accem.png"]["estado"], "ilegible")
        self.assertIn("logo_file", self.props("ent-01"))

    def test_uno_malo_no_tumba_a_los_demas(self):
        self.drive.poner("Mojo de Caña.png", b"rota")
        self.drive.poner("CEAR.pdf", b"%PDF", "application/pdf")
        self.drive.poner("Afedes.heic", b"heic", "image/heif")
        self.drive.poner("Notas del equipo", tipo="application/vnd.google-apps.document")
        self.drive.poner("Logos viejos", tipo=L.CARPETA)
        self.drive.poner("Radio Ecca.png", imagen(color=BLANCO))
        gordo = self.drive.poner("Mundo Nuevo GC.png", imagen())
        self.drive.archivos[gordo]["size"] = str(L.MAX_BYTES + 1)
        self.drive.poner("Accem.png", imagen())
        self.sync()
        self.assertEqual({n: a["estado"] for n, a in self.fichas().items()},
                         {"Mojo de Caña.png": "ilegible", "CEAR.pdf": "formato", "Afedes.heic": "formato",
                          "Notas del equipo": "formato", "Logos viejos": "carpeta", "Radio Ecca.png": "blanca",
                          "Mundo Nuevo GC.png": "grande", "Accem.png": "publicado"})
        self.assertEqual(len(self.pngs()), 1)

    def test_drive_caido_deja_los_logos(self):
        self.drive.poner("Accem.png", imagen())
        self.sync()
        antes = self.foto()
        self.drive.caido = True
        salida = self.sync()
        self.assertEqual(self.foto(), antes)
        self.assertIn("::warning::No se han podido actualizar los logos (ConnectionError: 503)", salida)

    def test_drive_caido_no_para_los_datos_nuevos(self):
        self.drive.poner("Accem.png", imagen())
        self.sync()
        self.drive.caido = True
        fs = entidades()
        fs[1]["properties"]["name"] = "Accem (nombre nuevo)"
        self.sync(fs)
        self.assertEqual(self.props("ent-01")["name"], "Accem (nombre nuevo)")
        self.assertIn("logo_file", self.props("ent-01"))

    def test_carpeta_vacia_de_golpe(self):
        for n in ("Accem.png", "CEAR.png"):
            self.drive.poner(n, imagen())
        self.sync()
        antes = self.foto()
        self.drive.lista_vacia = True  # la lista sale vacía, pero los archivos siguen ahí
        self.assertIn("::warning::", self.sync())
        self.assertEqual(self.foto(), antes)

    def test_quitar_el_unico_logo_si_vale(self):
        i = self.drive.poner("Accem.png", imagen())
        self.sync()
        self.drive.quitar(i)
        self.sync()
        self.assertNotIn("logo_file", self.props("ent-01"))
        self.assertEqual(self.pngs(), set())

    def test_muchos_menos_archivos(self):
        ids = [self.drive.poner(n, imagen()) for n in
               ("Accem.png", "CEAR.png", "Afedes.png", "Radio Ecca.png", "Danzarte.png", "Mentor Day.png",
                "Mojo de Caña.png", "Casa Honduras.png")]
        self.sync()
        antes = self.foto()
        for i in ids[:5]:
            self.drive.quitar(i)
        self.assertIn("faltan de la carpeta 5 de los 8 logos publicados", self.sync())
        self.assertEqual(self.foto(), antes)
        os.environ["BAJADA_MAXIMA_PCT"] = "100"
        self.addCleanup(os.environ.pop, "BAJADA_MAXIMA_PCT")
        self.sync()
        self.assertEqual(len(self.pngs()), 3)

    def test_borrar_los_que_no_valian_no_congela_nada(self):
        accem = self.drive.poner("Accem.png", imagen())
        self.drive.poner("CEAR.png", imagen())
        malos = [self.drive.poner(f"foto {i}.heic", b"heic", "image/heif") for i in range(6)]
        self.sync()
        for i in (accem, *malos):
            self.drive.quitar(i)
        self.drive.poner("Radio Ecca.png", imagen())
        self.sync()
        self.assertNotIn("logo_file", self.props("ent-01"))
        self.assertEqual({n: a["estado"] for n, a in self.fichas().items()},
                         {"CEAR.png": "publicado", "Radio Ecca.png": "publicado"})

    def test_que_queden_los_que_no_valen_no_tapa_la_bajada(self):
        ids = [self.drive.poner(n, imagen()) for n in ("Accem.png", "CEAR.png", "Afedes.png", "Radio Ecca.png")]
        for i in range(6):
            self.drive.poner(f"foto {i}.heic", b"heic", "image/heif")
        self.sync()
        antes = self.foto()
        for i in ids:
            self.drive.quitar(i)
        self.assertIn("faltan de la carpeta 4 de los 4 logos publicados", self.sync())
        self.assertEqual(self.foto(), antes)

    def test_borrarlos_y_volver_a_subirlos(self):
        nombres = ("Accem.png", "CEAR.png", "Afedes.png", "Radio Ecca.png", "Danzarte.png")
        ids = [self.drive.poner(n, imagen()) for n in nombres]
        self.sync()
        antes = self.pngs()
        for i in ids:
            self.drive.quitar(i)
        for n in nombres:
            self.drive.poner(n, imagen(color=(177, 82, 101, 255)))
        self.sync()
        self.assertEqual({a["estado"] for a in self.fichas().values()}, {"publicado"})
        self.assertEqual((len(self.pngs()), self.pngs() & antes), (6, set()))  # Danzarte sale dos veces

    def test_una_descarga_que_falla_deja_el_logo_anterior(self):
        i = self.drive.poner("Accem.png", imagen())
        self.sync()
        antes = self.props("ent-01")["logo_file"]
        self.drive.poner("Accem.png", imagen(color=(1, 2, 3, 255)), ident=i)
        self.drive.poner("CEAR.png", imagen())
        self.drive.no_baja.add(i)
        self.sync()
        self.assertEqual(self.fichas()["Accem.png"]["estado"], "pendiente")
        self.assertEqual(self.props("ent-01")["logo_file"], antes)
        self.assertEqual(self.fichas()["CEAR.png"]["estado"], "publicado")
        self.drive.no_baja.clear()
        self.sync()
        self.assertNotEqual(self.props("ent-01")["logo_file"], antes)

    def test_si_nada_baja_deja_de_insistir(self):
        self.drive.no_baja = {self.drive.poner(n, imagen(color=(i, 0, 0, 255))) for i, n in enumerate(
            ("Accem.png", "CEAR.png", "Afedes.png", "Radio Ecca.png", "Danzarte.png"))}
        self.sync()
        self.assertEqual(len(self.drive.bajados), L.MAX_FALLOS_SEGUIDOS)

    def test_los_que_no_dejan_bajar_no_frenan_al_resto(self):
        prohibido = Exception("403")
        prohibido.resp = type("Resp", (), {"status": 403})()
        malos = {self.drive.poner(n, imagen(color=(i, 0, 0, 255))) for i, n in enumerate(
            ("Accem.png", "Afedes.png", "ABIA.png", "Mentor Day.png"))}
        bajar = self.drive.descargar

        def descargar(ident):
            if ident in malos:
                raise prohibido
            return bajar(ident)
        self.drive.descargar = descargar
        self.drive.poner("Radio Ecca.png", imagen())
        self.sync()
        self.assertEqual(self.fichas()["Radio Ecca.png"]["estado"], "publicado")

    def test_logos_json_roto_no_pierde_nada(self):
        self.drive.poner("Accem.png", imagen())
        self.sync()
        antes = self.foto()
        with open(os.path.join(self.raiz, "logos.json"), "w") as fh:
            fh.write("<<<<<<< HEAD")
        self.sync()
        self.assertEqual(self.foto(), antes)

    def test_un_id_raro_no_escribe_fuera(self):
        fs = entidades()
        fs[1]["properties"]["id"] = "../../fuera"
        self.drive.poner("Accem.png", imagen())
        self.sync(fs)
        self.assertEqual(self.fichas()["Accem.png"]["estado"], "sin_id")
        self.assertEqual(self.pngs(), set())

    def test_un_id_repetido_no_reparte_el_logo(self):
        """Duplicar una fila para dar de alta otra entidad y no cambiarle el ID."""
        self.drive.poner("Accem.png", imagen())
        self.sync()
        publicado = self.props("ent-01")["logo_file"]
        fs = entidades() + entidades([("Asociación Recién Copiada", "")])
        fs[-1]["properties"]["id"] = "ent-01"

        def con_logo():
            with open(self.geojson, encoding="utf-8") as fh:
                return [f["properties"]["name"] for f in json.load(fh)["features"]
                        if "logo_file" in f["properties"]]
        self.drive.caido = True
        self.sync(fs)
        self.assertEqual(con_logo(), [])
        self.drive.caido = False
        self.drive.poner("Recién Copiada.png", imagen(color=(177, 82, 101, 255)))
        self.sync(fs)
        self.assertEqual(con_logo(), [])
        self.assertEqual({a["estado"] for a in self.fichas().values()}, {"sin_id"})
        fs[-1]["properties"]["id"] = "ent-99"
        self.sync(fs)
        self.assertEqual(con_logo(), ["Asociación Accem", "Asociación Recién Copiada"])
        self.assertEqual(self.props("ent-01")["logo_file"], publicado)

    def test_un_nombre_con_saltos_no_cuela_ordenes(self):
        self.drive.poner("Cruz Roja\n::error::fuera.png", imagen())
        self.assertNotIn("\n::error::", self.sync())


if __name__ == "__main__":
    unittest.main()
