"""Pruebas de las reglas de negocio (no requiere interfaz grafica).

Uso:
    set SPAMED_DATA_DIR=%TEMP%\\spamed_test
    python tests\\test_negocio.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

TMP = Path(tempfile.gettempdir()) / "spamed_pruebas"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["SPAMED_DATA_DIR"] = str(TMP)

from spamed.core import bcra, calculos, db, repo  # noqa: E402

fallos: list[str] = []


def check(condicion: bool, descripcion: str) -> None:
    estado = "OK  " if condicion else "FALLA"
    print(f"  [{estado}] {descripcion}")
    if not condicion:
        fallos.append(descripcion)


def seccion(titulo: str) -> None:
    print(f"\n{titulo}")


def _probar_plantilla() -> None:
    """La plantilla que se descarga tiene que entrar tal cual al importador,
    con las columnas y hojas nuevas (CUIT, contactos, contador, voucher,
    facturas). Se importa sobre una base limpia, dos veces: la segunda no
    tiene que duplicar nada."""
    import openpyxl
    from spamed.core import importador, plantilla
    base = TMP / "base_plantilla"
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True)
    db.cerrar()
    os.environ["SPAMED_DATA_DIR"] = str(base)
    try:
        db.conectar()
        ruta = plantilla.generar(base / "Plantilla.xlsx")
        wb = openpyxl.load_workbook(ruta)
        check({"Contactos", "Facturas"} <= set(wb.sheetnames),
              "la plantilla trae las hojas Contactos y Facturas")
        enc_res = [c.value for c in wb["Reservas"][1]]
        enc_prov = [c.value for c in wb["Proveedores"][1]]
        check({"voucher_operador", "archivo_voucher", "enviado_contador"}
              <= set(enc_res) and {"razon_social", "cuit"} <= set(enc_prov),
              "Reservas y Proveedores traen las columnas nuevas")
        # El voucher de ejemplo apunta a un archivo real para probar el
        # adjunto; y se agrega un operador con un CUIT invalido.
        voucher = base / "voucher.pdf"
        voucher.write_bytes(b"%PDF-1.4")
        ws = wb["Reservas"]
        ws.cell(2, enc_res.index("archivo_voucher") + 1, str(voucher))
        ws.cell(2, enc_res.index("enviado_contador") + 1, "15/11/2026")
        wp = wb["Proveedores"]
        wp.cell(3, 1, "Malo SRL")
        wp.cell(3, enc_prov.index("cuit") + 1, "20-11111111-1")
        wb.save(ruta)

        res = importador.importar(ruta)
        prov = [p for p in repo.Proveedores.listar() if p["nombre"] == "Amichi"][0]
        check(prov["cuit"] == "30-71234567-1"
              and prov["razon_social"] == "Amichi Viajes SA",
              "importa CUIT y razón social del operador")
        malo = [p for p in repo.Proveedores.listar() if p["nombre"] == "Malo SRL"][0]
        check(malo["cuit"] is None and any("Malo SRL" in a for a in res.avisos),
              "un CUIT inválido no frena la importación: queda vacío y avisa")
        cs = repo.ProveedorContactos.listar(prov["id"])
        pred = [c for c in cs if c["predeterminado"]]
        check(len(cs) == 2 and len(pred) == 1 and pred[0]["nombre"] == "Juan Perez"
              and prov["contacto"] == "Juan Perez",
              "importa los contactos con su predeterminado")
        r = repo.Reservas.por_file("R2601")
        check(r["voucher_recibido"] and r["enviado_contador"] == "2026-11-15",
              "importa la fecha del voucher del operador y del envío al contador")
        check(len(repo.Reservas.vouchers_operador(r["id"])) == 1,
              "el archivo del voucher queda adjuntado al file")
        facts = repo.Facturas.listar(reserva_id=r["id"])
        check(len(facts) == 2 and {f["sentido"] for f in facts}
              == {"Emitida", "Recibida"}
              and any(f["cae"] == "75123456789012" for f in facts),
              "importa las facturas emitidas y recibidas del file")
        check(res.contactos == 2 and res.facturas == 2
              and "Facturas: 2" in res.resumen(),
              "el resumen de la importación cuenta contactos y facturas")

        importador.importar(ruta)
        check(len(repo.ProveedorContactos.listar(prov["id"])) == 2
              and len(repo.Facturas.listar(reserva_id=r["id"])) == 2
              and len(repo.Reservas.vouchers_operador(r["id"])) == 1,
              "reimportar la misma planilla no duplica contactos, facturas ni vouchers")

        importador.importar(ruta, limpiar=True)
        check(len(repo.Facturas.listar()) == 2,
              "importar limpiando deja solo lo de la planilla")
    finally:
        db.cerrar()
        os.environ["SPAMED_DATA_DIR"] = str(TMP)
        db.conectar()


def _probar_migracion_120() -> None:
    """Las pruebas crean la base de cero y no ven errores de migracion (ver
    CLAUDE.md). Aca se arma una base con el esquema actual, se la "baja" a
    1.1.1 (sin las tablas ni columnas de 1.2.0, con un operador que tenia
    contacto y telefono cargados) y se reconecta para que migre."""
    import sqlite3
    viejo = TMP / "base_111"
    shutil.rmtree(viejo, ignore_errors=True)
    viejo.mkdir(parents=True)
    db.cerrar()
    os.environ["SPAMED_DATA_DIR"] = str(viejo)
    db.conectar()
    db.cerrar()
    con = sqlite3.connect(str(viejo / "spamed.db"))
    con.executescript("""
        DROP VIEW v_reservas_saldos;
        DROP TABLE facturas;
        DROP TABLE proveedor_contactos;
        ALTER TABLE reservas DROP COLUMN enviado_contador;
        ALTER TABLE adjuntos DROP COLUMN categoria;
        ALTER TABLE proveedores DROP COLUMN razon_social;
        ALTER TABLE proveedores DROP COLUMN cuit;
        INSERT INTO proveedores (nombre, contacto, telefono)
            VALUES ('Viejo SA', 'Marta', '4444');
        INSERT INTO proveedores (nombre) VALUES ('Sin contacto');
        INSERT INTO clientes (dni, nombre, apellido) VALUES ('9', 'C', 'D');
        INSERT INTO vendedores (dni, nombre, apellido) VALUES ('8', 'V', 'W');
        INSERT INTO reservas (file, cliente_id, vendedor_id, proveedor_id,
                              importe_cliente) VALUES ('R1', 1, 1, 1, 100);
    """)
    con.commit()
    con.close()
    try:
        db.conectar()
        cols_r = {f["name"] for f in db.query("PRAGMA table_info(reservas)")}
        cols_p = {f["name"] for f in db.query("PRAGMA table_info(proveedores)")}
        cols_a = {f["name"] for f in db.query("PRAGMA table_info(adjuntos)")}
        check("enviado_contador" in cols_r and {"cuit", "razon_social"} <= cols_p
              and "categoria" in cols_a,
              "la migración agrega las columnas nuevas")
        r = repo.Reservas.obtener(1)
        check(r is not None and r["cant_facturas"] == 0
              and r["enviado_contador"] is None,
              "la vista recreada funciona sobre la base migrada")
        cs = repo.ProveedorContactos.listar(1)
        check(len(cs) == 1 and cs[0]["nombre"] == "Marta"
              and cs[0]["telefono"] == "4444" and cs[0]["predeterminado"] == 1,
              "el contacto viejo del operador pasa a ser su predeterminado")
        check(repo.ProveedorContactos.listar(2) == [],
              "un operador sin contacto no recibe uno inventado")
        db.cerrar()
        db.conectar()
        check(len(repo.ProveedorContactos.listar(1)) == 1,
              "volver a arrancar no duplica el contacto")
        repo.Facturas.guardar({"sentido": "Recibida", "tipo": "Factura A",
                               "monto": 10, "reserva_id": 1})
        check(repo.Reservas.obtener(1)["cant_facturas"] == 1,
              "se pueden cargar facturas en la base migrada")
    finally:
        db.cerrar()
        os.environ["SPAMED_DATA_DIR"] = str(TMP)


def main() -> int:
    db.conectar()
    hoy = date.today()

    seccion("Maestros")
    cid = repo.Clientes.guardar(
        {"dni": "30111222", "nombre": "Lucia", "apellido": "Martinez"}
    )
    vid = repo.Vendedores.guardar(
        {"dni": "54654524", "nombre": "Rosa", "apellido": "Medrano",
         "comision_pct": 10}
    )
    pid = repo.Proveedores.guardar({"nombre": "Amichi", "moneda": "PESOS"})
    check(all((cid, vid, pid)), "alta de cliente, vendedor y proveedor")

    try:
        repo.Clientes.guardar({"dni": "30111222", "nombre": "X", "apellido": "Y"})
        check(False, "rechaza DNI duplicado")
    except repo.ErrorNegocio:
        check(True, "rechaza DNI duplicado")

    seccion("Ciclo de vida de una reserva")
    rid = repo.Reservas.guardar({
        "file": "R2601", "cliente_id": cid, "vendedor_id": vid,
        "proveedor_id": pid, "moneda": "PESOS",
        "importe_cliente": 1000, "costo_proveedor": 800,
        "fecha_vto_reserva": (hoy + timedelta(days=10)).isoformat(),
        "fecha_salida": (hoy + timedelta(days=60)).isoformat(),
        "fecha_regreso": (hoy + timedelta(days=70)).isoformat(),
    })
    r = repo.Reservas.obtener(rid)
    check(r["estado"] == "Cotizado", "alta -> Cotizado")
    check(r["saldo_cliente"] == 1000, "saldo cliente inicial = importe")
    check(r["saldo_proveedor"] == 800, "saldo proveedor inicial = costo")
    check(r["comision_vendedor"] == 20, "comision = 10% de la ganancia (200)")

    repo.Reservas.guardar({**dict(repo.Reservas.crudo(rid)),
                           "fecha_reserva": hoy.isoformat()})
    check(repo.Reservas.obtener(rid)["estado"] == "Reservado",
          "el cliente dice que si, sin pagar nada -> Reservado")

    repo.Caja.guardar({"tipo": "INGRESO", "fecha": hoy.isoformat(),
                       "concepto": "Sena", "reserva_id": rid,
                       "moneda": "PESOS", "monto": 250})
    r = repo.Reservas.obtener(rid)
    check(r["estado"] == "Confirmado", "cobro del 25% (la sena) -> Confirmado")
    check(r["saldo_cliente"] == 750, "el saldo baja al cobrar")

    repo.Caja.guardar({"tipo": "INGRESO", "fecha": hoy.isoformat(),
                       "concepto": "Saldo", "reserva_id": rid,
                       "moneda": "PESOS", "monto": 750})
    check(repo.Reservas.obtener(rid)["estado"] == "Confirmado",
          "cobro total del cliente, proveedor sin pagar -> sigue Confirmado")

    repo.Caja.guardar({"tipo": "EGRESO", "fecha": hoy.isoformat(),
                       "concepto": "Pago Proveedor", "reserva_id": rid,
                       "moneda": "PESOS", "monto": 800})
    r = repo.Reservas.obtener(rid)
    check(r["saldo_proveedor"] == 0,
          "el pago RESTA del saldo del proveedor (bug del Excel)")
    check(r["estado"] == "Emitido",
          "las dos puntas pagadas (cliente y proveedor) -> Emitido")

    check(not r["voucher_recibido"],
          "el voucher del operador todavia no llego")
    repo.Reservas.guardar({**dict(repo.Reservas.crudo(rid)),
                           "voucher_recibido": hoy.isoformat()})
    check(repo.Reservas.obtener(rid)["estado"] == "Emitido",
          "marcar el voucher recibido no cambia el estado (es un dato dentro"
          " de Emitido, no un gatillo)")

    seccion("Estados por fecha")
    base = {"importe_cliente": 100, "cobrado_cliente": 100,
            "saldo_cliente": 0, "saldo_proveedor": 0, "cancelada": 0}
    check(calculos.estado_reserva(
        {**base, "fecha_salida": (hoy - timedelta(days=1)).isoformat(),
         "fecha_regreso": (hoy + timedelta(days=5)).isoformat()}) == "En Viaje",
        "entre salida y regreso -> En Viaje")
    check(calculos.estado_reserva(
        {**base, "fecha_regreso": (hoy - timedelta(days=1)).isoformat()}
    ) == "Finalizado", "despues del regreso -> Finalizado")
    check(calculos.estado_reserva(
        {"importe_cliente": 100, "cobrado_cliente": 0, "saldo_cliente": 100,
         "saldo_proveedor": 100, "cancelada": 0,
         "fecha_vto_reserva": (hoy - timedelta(days=1)).isoformat()}
    ) == "Vencido", "vencimiento pasado sin cobros -> Vencido")
    check(calculos.estado_reserva(
        {"importe_cliente": 100, "cobrado_cliente": 0, "saldo_cliente": 100,
         "saldo_proveedor": 100, "cancelada": 0,
         "fecha_reserva": hoy.isoformat(),
         "fecha_vto_reserva": (hoy - timedelta(days=1)).isoformat()}
    ) == "Vencido",
        "vencido gana sobre Reservado: haber dicho que si no protege del "
        "vencimiento si no hay plata")
    check(calculos.estado_reserva(
        {"importe_cliente": 100, "cobrado_cliente": 30, "saldo_cliente": 70,
         "saldo_proveedor": 100, "cancelada": 0,
         "fecha_vto_reserva": (hoy - timedelta(days=1)).isoformat()}
    ) == "Vencido",
        "vencido gana sobre Confirmado: con la sena paga y saldo pendiente, "
        "el plazo vencido manda")
    check(calculos.estado_reserva(
        {"importe_cliente": 100, "cobrado_cliente": 100, "saldo_cliente": 0,
         "saldo_proveedor": 100, "cancelada": 0,
         "fecha_vto_reserva": (hoy - timedelta(days=1)).isoformat()}
    ) == "Confirmado",
        "un file que el cliente pago entero nunca queda Vencido")
    check(calculos.estado_reserva(
        {"importe_cliente": 100, "cobrado_cliente": 30, "saldo_cliente": 70,
         "saldo_proveedor": 100, "cancelada": 0,
         "fecha_vto_reserva": (hoy + timedelta(days=3)).isoformat()}
    ) == "Confirmado", "con la sena paga y el plazo vigente -> Confirmado")
    check(calculos.estado_reserva({**base, "cancelada": 1}) == "Cancelado",
          "cancelada gana sobre todo lo demas")

    seccion("Validaciones")
    casos = [
        ("file duplicado", lambda: repo.Reservas.guardar(
            {"file": "R2601", "cliente_id": cid, "vendedor_id": vid,
             "proveedor_id": pid})),
        ("reserva sin cliente", lambda: repo.Reservas.guardar(
            {"file": "R9999", "vendedor_id": vid, "proveedor_id": pid})),
        ("monto cero en caja", lambda: repo.Caja.guardar(
            {"tipo": "INGRESO", "fecha": hoy.isoformat(),
             "concepto": "x", "monto": 0})),
        ("moneda cruzada", lambda: repo.Caja.guardar(
            {"tipo": "INGRESO", "fecha": hoy.isoformat(), "concepto": "x",
             "monto": 10, "reserva_id": rid, "moneda": "DOLAR"})),
        ("regreso antes de salida", lambda: repo.Reservas.guardar(
            {"file": "R9998", "cliente_id": cid, "vendedor_id": vid,
             "proveedor_id": pid,
             "fecha_salida": "2026-12-10", "fecha_regreso": "2026-12-01"})),
        ("borrar file con movimientos", lambda: repo.Reservas.eliminar(rid)),
        ("borrar cliente con files", lambda: repo.Clientes.eliminar(cid)),
    ]
    for nombre, fn in casos:
        try:
            fn()
            check(False, f"rechaza {nombre}")
        except repo.ErrorNegocio:
            check(True, f"rechaza {nombre}")

    seccion("Numeracion y formato")
    check(repo.Reservas.sugerir_file() == "R2602",
          "sugiere el file siguiente (R2601 -> R2602)")
    check(calculos.money(1234567.89, "PESOS") == "$ 1.234.567,89",
          "formato de moneda argentino")
    check(calculos.dd_mm_yyyy("2026-03-09") == "09/03/2026",
          "formato de fecha dd/mm/aaaa")

    seccion("Caja general y reportes")
    repo.Caja.guardar({"tipo": "EGRESO", "fecha": hoy.isoformat(),
                       "concepto": "Sueldos", "moneda": "PESOS", "monto": 500})
    tot = {t["moneda"]: t for t in repo.Caja.totales()}
    check(tot["PESOS"]["ingresos"] == 1000 and tot["PESOS"]["egresos"] == 1300,
          "totales de caja separados por moneda")
    check(len(repo.Reportes.comisiones()) == 1, "reporte de comisiones")
    check(repo.Reportes.dashboard()["cant_activas"] == 1, "tablero responde")

    seccion("Comisión del mayorista")
    pid2 = repo.Proveedores.guardar(
        {"nombre": "Mayorista12", "comision_pct": 12, "transfiere_neto": 1})
    rid2 = repo.Reservas.guardar({
        "file": "R2610", "cliente_id": cid, "vendedor_id": vid,
        "proveedor_id": pid2, "moneda": "PESOS", "importe_cliente": 1000000,
        "fecha_reserva": hoy.isoformat(),
    })
    r2 = repo.Reservas.obtener(rid2)
    check(abs(r2["comision_agencia"] - 120000) < 0.01,
          "comisión de la agencia = 12% de la venta")
    check(abs(r2["costo_proveedor"] - 880000) < 0.01,
          "costo del proveedor = venta - comisión")
    check(abs(r2["comision_vendedor"] - 12000) < 0.01,
          "comisión del vendedor = 10% de la comisión de la agencia")
    check(abs(r2["margen_neto"] - 108000) < 0.01,
          "margen de la agencia = comisión - parte del vendedor")
    check(r2["transfiere_neto"] == 1, "hereda el flag de pago neto")

    seccion("Variantes de operador (nacional/internacional x moneda)")
    check(repo.Reservas.obtener(rid2)["pct_proveedor"] == 12,
          "sin tipo_viaje, sigue usando la comisión general")
    repo.ProveedorVariantes.guardar({
        "proveedor_id": pid2, "tipo_viaje": "Nacional", "moneda": "PESOS",
        "comision_pct": 20, "transfiere_neto": 0})
    rid_var = repo.Reservas.guardar({
        "file": "R2611", "cliente_id": cid, "vendedor_id": vid,
        "proveedor_id": pid2, "moneda": "PESOS", "tipo_viaje": "Nacional",
        "importe_cliente": 100000})
    r_var = repo.Reservas.obtener(rid_var)
    check(r_var["pct_proveedor"] == 20,
          "con tipo_viaje que matchea la variante, usa su comisión")
    check(r_var["transfiere_neto"] == 0, "y también su forma de pago")
    check(repo.Reservas.obtener(rid2)["pct_proveedor"] == 12,
          "un file sin tipo_viaje no se ve afectado por la variante")
    rid_var2 = repo.Reservas.guardar({
        "file": "R2612", "cliente_id": cid, "vendedor_id": vid,
        "proveedor_id": pid2, "moneda": "PESOS", "tipo_viaje": "Internacional",
        "importe_cliente": 100000})
    check(repo.Reservas.obtener(rid_var2)["pct_proveedor"] == 12,
          "sin variante para Internacional, cae a la general")
    try:
        repo.ProveedorVariantes.guardar({
            "proveedor_id": pid2, "tipo_viaje": "Nacional", "moneda": "PESOS",
            "comision_pct": 5})
        check(False, "rechaza una variante duplicada")
    except repo.ErrorNegocio:
        check(True, "rechaza una variante duplicada")

    seccion("Servicios (varios proveedores)")
    repo.Servicios.guardar({"reserva_id": rid2, "proveedor_id": pid2,
                            "concepto": "Aereo", "costo": 500000})
    repo.Servicios.guardar({"reserva_id": rid2, "proveedor_id": pid,
                            "concepto": "Hotel", "costo": 300000})
    r2 = repo.Reservas.obtener(rid2)
    check(r2["cant_servicios"] == 2, "se cargan dos servicios")
    check(abs(r2["costo_proveedor"] - 800000) < 0.01,
          "el costo pasa a ser la suma de los servicios")

    seccion("Pasajeros y plan de cuotas")
    repo.Pasajeros.guardar({"reserva_id": rid2, "nombre": "Ana Perez",
                            "vto_pasaporte": (hoy + timedelta(days=60)).isoformat()})
    check(len(repo.Pasajeros.listar(rid2)) == 1, "alta de pasajero")
    check(len(repo.Pasajeros.pasaportes_por_vencer()) == 1,
          "detecta pasaportes por vencer")
    repo.Cuotas.generar_plan(rid2, 4, hoy.isoformat(), 30)
    cs = repo.Cuotas.listar(rid2)
    check(len(cs) == 4, "genera 4 cuotas")
    check(abs(sum(c["importe"] for c in cs) - 1000000) < 0.01,
          "las cuotas suman el saldo exacto")

    seccion("Duplicar")
    nid = repo.Reservas.duplicar(rid2)
    n = repo.Reservas.obtener(nid)
    check(n["file"] != r2["file"], "el duplicado recibe un file nuevo")
    check(n["cant_servicios"] == 2, "copia los servicios")
    check(len(repo.Pasajeros.listar(nid)) == 1, "copia los pasajeros")
    check(n["cobrado_cliente"] == 0, "no copia los movimientos de caja")

    seccion("Cancelación con devolución")
    repo.Caja.guardar({"tipo": "INGRESO", "fecha": hoy.isoformat(),
                       "concepto": "Sena", "reserva_id": nid,
                       "moneda": "PESOS", "monto": 200000})
    try:
        repo.Reservas.cancelar(nid, "prueba", 500000, True)
        check(False, "rechaza devolver más de lo cobrado")
    except repo.ErrorNegocio:
        check(True, "rechaza devolver más de lo cobrado")
    repo.Reservas.cancelar(nid, "se arrepintió", 150000, True)
    n = repo.Reservas.obtener(nid)
    check(n["estado"] == "Cancelado", "el file queda cancelado")
    check(abs(n["devuelto"] - 150000) < 0.01, "registra la devolución en caja")

    seccion("Cierre y liquidaciones")
    res = repo.Cierre.resumen(hoy.year, hoy.month)
    check(bool(res), "arma el resumen del mes")
    pesos = [d for d in res if d["moneda"] == "PESOS"]
    check(bool(pesos) and pesos[0]["files"] >= 1, "cuenta los files del mes")
    liq = repo.Liquidaciones.calcular(hoy.year, hoy.month)
    check(bool(liq), "calcula comisiones a liquidar")
    if liq:
        l = liq[0]
        repo.Liquidaciones.marcar_pagada(
            l["vendedor_id"], hoy.year, hoy.month, l["moneda"], l["importe"])
        check(repo.Liquidaciones.calcular(
            hoy.year, hoy.month)[0]["pagada"], "marca la liquidación pagada")
    try:
        repo.Cierre.cerrar(hoy.year, hoy.month)
        check(False, "no deja cerrar el mes en curso")
    except repo.ErrorNegocio:
        check(True, "no deja cerrar el mes en curso")

    seccion("Gastos fijos y arqueo")
    repo.GastosFijos.guardar({"concepto": "Internet", "moneda": "PESOS",
                              "importe": 45000, "dia_mes": 10})
    n1 = repo.GastosFijos.generar_mes(hoy.year, hoy.month)
    n2 = repo.GastosFijos.generar_mes(hoy.year, hoy.month)
    check(n1 == 1 and n2 == 0, "genera el gasto una sola vez por mes")
    try:
        repo.GastosFijos.guardar({"concepto": "X", "importe": 1, "dia_mes": 31})
        check(False, "rechaza día 31")
    except repo.ErrorNegocio:
        check(True, "rechaza día 31")
    try:
        repo.GastosFijos.guardar({"concepto": "Seguro", "importe": 1000,
                                  "periodicidad": "Anual"})
        check(False, "rechaza periodicidad no mensual sin fecha de inicio")
    except repo.ErrorNegocio:
        check(True, "rechaza periodicidad no mensual sin fecha de inicio")

    gid_seguro = repo.GastosFijos.guardar({
        "concepto": "Seguro", "moneda": "PESOS", "importe": 50000,
        "dia_mes": 10, "periodicidad": "Trimestral",
        "fecha_inicio": f"{hoy.year}-01-01"})
    # Ojo: generar_mes() tambien reevalua "Internet" (mensual, ya cargado
    # arriba) en cada mes del loop, asi que el conteo hay que hacerlo por
    # concepto (via cuotas_generadas de ESTE gasto), no sumando el total
    # que devuelve generar_mes().
    for m in range(1, 13):
        repo.GastosFijos.generar_mes(hoy.year, m)
    fila_seguro = [g for g in repo.GastosFijos.listar() if g["id"] == gid_seguro][0]
    check(fila_seguro["cuotas_generadas"] == 4,
          "trimestral genera exactamente 4 veces en el año")

    gid_cuota = repo.GastosFijos.guardar({
        "concepto": "Cuota equipo", "moneda": "PESOS", "importe": 20000,
        "dia_mes": 1, "cantidad_cuotas": 3})
    for m in range(1, 6):
        repo.GastosFijos.generar_mes(2030, m)
    fila_cuota = [g for g in repo.GastosFijos.listar() if g["id"] == gid_cuota][0]
    check(fila_cuota["cuotas_generadas"] == 3,
          "con cantidad_cuotas=3 se corta después de la tercera")

    repo.Arqueos.guardar({"fecha": hoy.isoformat(), "moneda": "PESOS",
                          "saldo_contado": 0})
    check(repo.Arqueos.listar()[0]["diferencia"] is not None,
          "el arqueo calcula la diferencia")

    seccion("DNI y tarjetas de referencia del cliente")
    repo.Clientes.guardar({
        "id": cid, "dni": "30111222", "apellido": "Martinez", "nombre": "Lucia",
        "dni_vencimiento": (hoy + timedelta(days=30)).isoformat()})
    check(len(repo.Clientes.dni_por_vencer(dias=90)) == 1,
          "detecta el DNI por vencer")
    mm_aa = f"{(hoy.month % 12) + 1:02d}/{str(hoy.year)[2:]}"
    repo.TarjetasCliente.guardar({
        "cliente_id": cid, "marca": "Visa", "ultimos4": "1234",
        "vencimiento": mm_aa})
    check(len(repo.TarjetasCliente.listar(cid)) == 1, "alta de tarjeta")
    check(len(repo.TarjetasCliente.por_vencer(dias=60)) == 1,
          "detecta tarjetas por vencer (MM/AA dentro de la ventana)")
    try:
        repo.TarjetasCliente.guardar({"cliente_id": cid, "ultimos4": "12"})
        check(False, "rechaza últimos 4 dígitos inválidos")
    except repo.ErrorNegocio:
        check(True, "rechaza últimos 4 dígitos inválidos")
    try:
        repo.TarjetasCliente.guardar({"cliente_id": cid, "vencimiento": "2027-08"})
        check(False, "rechaza vencimiento con formato distinto de MM/AA")
    except repo.ErrorNegocio:
        check(True, "rechaza vencimiento con formato distinto de MM/AA")

    seccion("Cotización del BCRA (guardado local, sin depender de internet)")
    bcra.guardar_manual(1234.5)
    valor, fecha = bcra.ultima_guardada()
    check(valor == 1234.5 and fecha is not None,
          "guarda y recupera la última cotización")
    url_original = bcra.URL
    bcra.URL = "https://esto-no-deberia-existir.invalido/x"
    try:
        bcra.obtener_online()
        check(False, "una URL inválida debería fallar")
    except bcra.ErrorCotizacion:
        check(True, "un fallo de red cae en ErrorCotizacion, no rompe")
    bcra.URL = url_original
    valor2, _ = bcra.ultima_guardada()
    check(valor2 == 1234.5,
          "la última cotización guardada no se toca si falla la red")

    seccion("Seguimiento y estado de cuenta")
    repo.Seguimientos.guardar({
        "cliente_id": cid, "fecha": hoy.isoformat(), "canal": "WhatsApp",
        "nota": "Lo piensa", "proximo": (hoy + timedelta(days=2)).isoformat()})
    check(len(repo.Seguimientos.listar(pendientes=True)) == 1,
          "detecta seguimientos por recontactar")
    ec = repo.Reportes.estado_cuenta(cid)
    check(bool(ec["files"]) and bool(ec["totales"]),
          "arma el estado de cuenta del cliente")

    seccion("Resolucion de recursos en el .exe empaquetado")
    # Regresion del bug de la 1.1.0: con la app congelada, una carpeta
    # <bundle>/spamed/recursos/ creada en caliente le ganaba a la carpeta
    # de recursos real y dejaba las diez pantallas HTML en
    # ERR_FILE_NOT_FOUND. Se simula el layout congelado sin Qt.
    simulado = TMP / "bundle_simulado"
    (simulado / "recursos" / "web" / "inicio").mkdir(parents=True, exist_ok=True)
    (simulado / "recursos" / "web" / "inicio" / "index.html").write_text("<h1>ok</h1>")
    # El senuelo: lo que creaba escribir_tokens_css() al arrancar.
    senuelo = simulado / "spamed" / "recursos" / "web" / "comun"
    senuelo.mkdir(parents=True, exist_ok=True)
    (senuelo / "tokens.css").write_text(":root{}")

    from spamed.core import config as _cfg
    sys.frozen = True            # type: ignore[attr-defined]
    sys._MEIPASS = str(simulado)  # type: ignore[attr-defined]
    try:
        check(_cfg.es_congelado(), "detecta que corre empaquetado")
        check(_cfg.dirs_recursos() == (simulado / "recursos",),
              "congelado busca solo en la carpeta de recursos del bundle")
        web = _cfg.buscar_recurso("web")
        check(web == simulado / "recursos" / "web",
              "la carpeta web resuelve a la del bundle, no al senuelo")
        check((web / "inicio" / "index.html").is_file(),
              "inicio/index.html se encuentra bajo esa carpeta")
        check(_cfg.buscar_recurso("no_existe.png") is None,
              "un recurso inexistente devuelve None")
    finally:
        del sys.frozen           # type: ignore[attr-defined]
        del sys._MEIPASS         # type: ignore[attr-defined]
    check(not _cfg.es_congelado(), "vuelve a modo desarrollo al restaurar sys")

    seccion("Facturas (1.2.0)")
    rid_f = repo.Reservas.guardar(
        {"file": "R7001", "cliente_id": cid, "vendedor_id": vid,
         "proveedor_id": pid, "moneda": "PESOS", "importe_cliente": 1000,
         "fecha_reserva": hoy.isoformat()})
    mid_f = repo.Caja.guardar(
        {"tipo": "INGRESO", "fecha": hoy.isoformat(), "concepto": "Pago Cliente",
         "monto": 500, "reserva_id": rid_f, "moneda": "PESOS",
         "medio_pago": "Efectivo"})
    archivo = TMP / "factura_prueba.pdf"
    archivo.write_bytes(b"%PDF-1.4 prueba")
    fid = repo.Facturas.guardar(
        {"sentido": "Emitida", "tipo": "Factura B", "numero": "0001-00000001",
         "fecha": hoy.isoformat(), "monto": 500, "cae": "12345678901234",
         "movimiento_id": mid_f, "ruta": str(archivo)})
    fac = repo.Facturas.obtener(fid)
    check(fac["reserva_id"] == rid_f and fac["moneda"] == "PESOS",
          "la factura cargada desde caja hereda el file y la moneda del movimiento")
    check(repo.Reservas.obtener(rid_f)["cant_facturas"] == 1,
          "la vista cuenta las facturas del file")
    repo.Facturas.guardar(
        {"sentido": "Recibida", "tipo": "Factura A", "fecha": hoy.isoformat(),
         "monto": 800, "reserva_id": rid_f, "contraparte": "Amichi"})
    for nombre, datos in (
        ("CAE de largo incorrecto", {"cae": "123"}),
        ("monto cero", {"monto": 0}),
        ("sin file ni movimiento", {"reserva_id": None, "movimiento_id": None}),
        ("sentido invalido", {"sentido": "Otra"}),
        ("moneda distinta a la del file", {"moneda": "DOLAR"}),
    ):
        try:
            repo.Facturas.guardar({"sentido": "Emitida", "tipo": "Factura B",
                                   "monto": 10, "reserva_id": rid_f, **datos})
            check(False, f"factura: rechaza {nombre}")
        except repo.ErrorNegocio:
            check(True, f"factura: rechaza {nombre}")

    res = repo.Facturas.exportar_zip(hoy.isoformat(), hoy.isoformat(),
                                     TMP / "facturas.zip")
    import zipfile
    with zipfile.ZipFile(res["ruta"]) as z:
        nombres = z.namelist()
    check(res["cantidad"] == 2 and "indice.xlsx" in nombres
          and any(n.endswith(".pdf") for n in nombres),
          "el zip del rango trae el archivo de la factura y el indice")
    try:
        repo.Facturas.exportar_zip("2000-01-01", "2000-01-31", TMP / "vacio.zip")
        check(False, "exportar un rango sin facturas avisa")
    except repo.ErrorNegocio:
        check(True, "exportar un rango sin facturas avisa")

    repo.Caja.eliminar(mid_f)
    check(repo.Facturas.obtener(fid) is not None
          and repo.Facturas.obtener(fid)["movimiento_id"] is None,
          "borrar el movimiento deja la factura en el file")
    mid_suelto = repo.Caja.guardar(
        {"tipo": "EGRESO", "fecha": hoy.isoformat(), "concepto": "Luz",
         "monto": 100, "moneda": "PESOS"})
    fid_suelta = repo.Facturas.guardar(
        {"sentido": "Recibida", "tipo": "Factura C", "monto": 100,
         "movimiento_id": mid_suelto})
    repo.Caja.eliminar(mid_suelto)
    check(repo.Facturas.obtener(fid_suelta) is None,
          "borrar un movimiento sin file borra su factura (no queda huerfana)")

    seccion("Enviado al contador y voucher del operador (1.2.0)")
    repo.Reservas.marcar_enviado_contador(rid_f)
    check(repo.Reservas.obtener(rid_f)["enviado_contador"] == hoy.isoformat(),
          "marca la fecha de envio al contador")
    check(any(r["id"] == rid_f for r in repo.Reservas.listar(contador="si"))
          and not any(r["id"] == rid_f for r in repo.Reservas.listar(contador="no")),
          "el filtro por envio al contador separa los files")
    repo.Reservas.guardar({**dict(repo.Reservas.crudo(rid_f)), "notas": "x"})
    check(repo.Reservas.obtener(rid_f)["enviado_contador"] == hoy.isoformat(),
          "guardar el file desde el dialogo no borra la marca del contador")
    repo.Reservas.marcar_enviado_contador(rid_f, enviado=False)
    check(repo.Reservas.obtener(rid_f)["enviado_contador"] is None,
          "se puede desmarcar")
    nuevo_dup = repo.Reservas.duplicar(rid_f)
    check(repo.Reservas.crudo(nuevo_dup)["voucher_recibido"] is None,
          "duplicar no copia el voucher recibido")
    check(not repo.Reservas.obtener(rid_f)["voucher_recibido"],
          "el voucher todavia no llego")
    repo.Reservas.adjuntar_voucher(rid_f, str(archivo))
    check(repo.Reservas.obtener(rid_f)["voucher_recibido"] == hoy.isoformat(),
          "adjuntar el voucher del operador lo marca como recibido")
    check(len(repo.Reservas.vouchers_operador(rid_f)) == 1,
          "el voucher queda como adjunto con su categoria")

    seccion("Operadores: CUIT, contactos y promedio (1.2.0)")
    check(calculos.cuit_valido("20-12345678-6"), "valida un CUIT correcto")
    check(not calculos.cuit_valido("20-12345678-5"),
          "rechaza un CUIT con verificador incorrecto")
    repo.Proveedores.guardar({**dict(repo.Proveedores.obtener(pid)),
                              "cuit": "20123456786", "razon_social": "Amichi SA"})
    check(repo.Proveedores.obtener(pid)["cuit"] == "20-12345678-6",
          "guarda el CUIT con guiones")
    try:
        repo.Proveedores.guardar({**dict(repo.Proveedores.obtener(pid)),
                                  "cuit": "123"})
        check(False, "rechaza un CUIT invalido")
    except repo.ErrorNegocio:
        check(True, "rechaza un CUIT invalido")
    c1 = repo.ProveedorContactos.guardar(
        {"proveedor_id": pid, "nombre": "Ana", "rol": "Comercial",
         "telefono": "111"})
    check(repo.ProveedorContactos.listar(pid)[0]["predeterminado"] == 1
          and repo.Proveedores.obtener(pid)["contacto"] == "Ana",
          "el primer contacto queda predeterminado y se copia a la ficha")
    c2 = repo.ProveedorContactos.guardar(
        {"proveedor_id": pid, "nombre": "Beto", "rol": "Comercial",
         "telefono": "222", "predeterminado": 1})
    pred = [c for c in repo.ProveedorContactos.listar(pid) if c["predeterminado"]]
    check(len(pred) == 1 and pred[0]["id"] == c2
          and repo.Proveedores.obtener(pid)["telefono"] == "222",
          "uno solo predeterminado: el nuevo desplaza al anterior")
    repo.ProveedorContactos.eliminar(c2)
    check(repo.Proveedores.obtener(pid)["contacto"] == "Ana"
          and repo.ProveedorContactos.listar(pid)[0]["id"] == c1,
          "al borrar el predeterminado, otro toma su lugar")
    prov = [p for p in repo.Proveedores.listar() if p["id"] == pid][0]
    activos = [r for r in repo.Reservas.listar()
               if r["proveedor_id"] == pid and not r["cancelada"]
               and r["moneda"] == "PESOS"]
    esperado = round(sum(r["importe_cliente"] for r in activos) / len(activos), 2)
    check(abs(prov["promedio"]["PESOS"] - esperado) < 0.01,
          "promedio de los files por moneda, sin cancelados")
    check("DOLAR" not in prov["promedio"] or prov["promedio"]["DOLAR"] > 0,
          "el promedio nunca mezcla monedas")
    check(any(p["id"] == pid for p in repo.Proveedores.listar(texto="Ana")),
          "la busqueda encuentra al operador por el nombre de un contacto")

    seccion("Backup")
    ruta = db.backup()
    check(ruta.exists() and ruta.stat().st_size > 0, "genera archivo de backup")

    seccion("Plantilla de carga inicial: generar e importar (1.2.0)")
    _probar_plantilla()

    seccion("Migración 1.2.0 sobre una base vieja (1.1.1)")
    _probar_migracion_120()

    print("\n" + "=" * 58)
    if fallos:
        print(f"  {len(fallos)} PRUEBA(S) FALLIDA(S):")
        for f in fallos:
            print(f"   - {f}")
        return 1
    print("  TODAS LAS PRUEBAS PASARON")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
