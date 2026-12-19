
import yfinance as yf
import pandas as pd
import numpy as np
import requests
import json
import time

from datetime import datetime, timezone
from pathlib import Path

# ==========================================
# 1. CONFIGURACION
# ==========================================

MERCADOS = {
    "Euro Stoxx 50": "^STOXX50E",
    "DAX": "^GDAXI",
    "Bovespa": "^BVSP",
    "RTSI - Rusia": "RTSI",
    "Sensex - India": "^BSESN",
    "Singapur": "^STI",
    "KOSPI - Corea": "^KS11",
    "Nikkei 225": "^N225",
    "Shanghai Composite": "000001.SS",
    "Dow Jones": "^DJI",
    "Nasdaq 100": "^NDX",
    "S&P 500": "^GSPC",
    "Hang Seng - Hong Kong": "^HSI",
    "S&P/ASX 200 - Australia": "^AXJO",
    "S&P/TSX Composite - Canada": "^GSPTSE",
    "Oro": "GC=F"
}

TOTAL = len(MERCADOS)

COLUMNAS = [
    "MM50 diaria",
    "MM200 diaria",
    "MM50 semanal",
    "MM200 semanal"
]

GRUPOS = {
    "MM50 diaria": ["MM50 diaria"],
    "MM200 diaria": ["MM200 diaria"],
    "Ambas diarias": [
        "MM50 diaria", "MM200 diaria"
    ],
    "MM50 semanal": ["MM50 semanal"],
    "MM200 semanal": ["MM200 semanal"],
    "Ambas semanales": [
        "MM50 semanal", "MM200 semanal"
    ],
    "Las cuatro medias": COLUMNAS
}

resultados = []
historicos = {}
detalle_medias = []
errores = []

# ==========================================
# 2. DESCARGA DE DATOS
# ==========================================

def descargar_yahoo(ticker):

    df = yf.Ticker(ticker).history(
        period="10y",
        interval="1d",
        auto_adjust=False,
        timeout=30
    )

    if df.empty:
        raise ValueError("Yahoo Finance sin datos")

    return df["Close"].dropna()


def descargar_rtsi():

    url = (
        "https://iss.moex.com/iss/history/"
        "engines/stock/markets/index/"
        "securities/RTSI.json"
    )

    inicio = (
        pd.Timestamp.now()
        - pd.DateOffset(years=10)
    ).strftime("%Y-%m-%d")

    filas = []
    offset = 0

    while True:

        respuesta = requests.get(
            url,
            params={
                "from": inicio,
                "start": offset,
                "iss.meta": "off"
            },
            timeout=15
        )

        respuesta.raise_for_status()

        datos = respuesta.json()["history"]

        if not datos["data"]:
            break

        filas.extend(datos["data"])
        offset += len(datos["data"])

        time.sleep(0.1)

    if not filas:
        raise ValueError("RTSI sin datos")

    df = pd.DataFrame(
        filas,
        columns=datos["columns"]
    )

    df["TRADEDATE"] = pd.to_datetime(
        df["TRADEDATE"]
    )

    df["CLOSE"] = pd.to_numeric(
        df["CLOSE"],
        errors="coerce"
    )

    return (
        df.set_index("TRADEDATE")["CLOSE"]
        .dropna()
        .sort_index()
    )


def obtener_cierre(nombre, ticker):

    if nombre != "RTSI - Rusia":
        return descargar_yahoo(ticker), "Yahoo Finance"

    try:
        return descargar_rtsi(), "MOEX"

    except Exception as e:

        print(f"MOEX no disponible: {e}")

        # Fuente alternativa: Stooq.
        # El simbolo debe devolver datos validos.

        url = "https://stooq.com/q/d/l/"

        respuesta = requests.get(
            url,
            params={
                "s": "^rts",
                "i": "d"
            },
            timeout=20
        )

        respuesta.raise_for_status()

        from io import StringIO

        df = pd.read_csv(
            StringIO(respuesta.text)
        )

        if (
            df.empty
            or "Date" not in df.columns
            or "Close" not in df.columns
        ):
            raise ValueError(
                "RTSI no disponible en MOEX ni Stooq"
            )

        df["Date"] = pd.to_datetime(df["Date"])

        cierre = pd.to_numeric(
            df.set_index("Date")["Close"],
            errors="coerce"
        ).dropna()

        return cierre, "Stooq"


# ==========================================
# 3. CLASIFICACION
# ==========================================

def clasificar(precio, media, inverso=False):

    if pd.isna(precio) or pd.isna(media):
        return "SIN DATOS"

    if precio == media:
        return "MIXTO"

    alcista = precio > media

    if inverso:
        alcista = not alcista

    return "ALCISTA" if alcista else "BAJISTA"


def clasificar_grupo(estados):

    if "SIN DATOS" in estados:
        return "SIN DATOS"

    if all(e == "ALCISTA" for e in estados):
        return "ALCISTA"

    if all(e == "BAJISTA" for e in estados):
        return "BAJISTA"

    return "MIXTO"


# ==========================================
# 4. CALCULO DE MEDIAS MOVILES
# ==========================================

for nombre, ticker in MERCADOS.items():

    print(f"Procesando {nombre}...", flush=True)

    try:

        cierre, fuente = obtener_cierre(
            nombre, ticker
        )

        cierre = pd.to_numeric(
            cierre, errors="coerce"
        ).dropna()

        if cierre.empty:
            raise ValueError("Sin cotizaciones")

        cierre.index = pd.to_datetime(
            cierre.index
        )

        if cierre.index.tz is not None:
            cierre.index = (
                cierre.index.tz_localize(None)
            )

        cierre = cierre.sort_index()

        cierre = cierre[
            ~cierre.index.duplicated(keep="last")
        ]

        semanal = cierre.resample(
            "W-FRI"
        ).last().dropna()

        precio = float(cierre.iloc[-1])

        fecha = cierre.index[-1]

        antiguedad = (
            pd.Timestamp.now(tz="UTC")
            .tz_localize(None).normalize()
            - fecha.normalize()
        ).days

        if antiguedad > 7:
            raise ValueError(
                f"Cotizacion desactualizada: {fecha}"
            )

        medias = {
            "MM50 diaria":
                cierre.rolling(50).mean().iloc[-1],

            "MM200 diaria":
                cierre.rolling(200).mean().iloc[-1],

            "MM50 semanal":
                semanal.rolling(50).mean().iloc[-1],

            "MM200 semanal":
                semanal.rolling(200).mean().iloc[-1]
        }

        inverso = False

        fila = {
            "Mercado": nombre,
            "Ticker": ticker,
            "Fuente": fuente,
            "Fecha": fecha.strftime("%Y-%m-%d"),
            "Cotizacion": round(precio, 2),
            "Antiguedad dias": antiguedad
        }

        for columna, media in medias.items():

            estado = clasificar(
                precio, media, inverso
            )

            fila[columna] = estado

            detalle_medias.append({
                "Mercado": nombre,
                "Media": columna,
                "Cotizacion": precio,
                "Valor media": media,
                "Distancia %": (
                    100 * (precio / media - 1)
                    if pd.notna(media) and media != 0
                    else np.nan
                ),
                "Estado": estado
            })

        for grupo, cols in GRUPOS.items():

            fila[grupo] = clasificar_grupo(
                [fila[c] for c in cols]
            )

        # HISTORICO SIN ANTICIPAR DATOS FUTUROS

        h = pd.DataFrame(index=cierre.index)

        semanas = cierre.index.to_period("W-FRI")

        cierres_semanales = cierre.groupby(
            semanas
        ).last()

        for periodo in [50, 200]:

            md = cierre.rolling(periodo).mean()

            diferencia = cierre - md

            if inverso:
                diferencia = -diferencia

            h[f"MM{periodo} diaria"] = (
                np.sign(diferencia)
            )

            suma_previas = (
                cierres_semanales
                .rolling(periodo - 1)
                .sum()
                .shift(1)
            )

            previas = pd.Series(
                semanas.map(suma_previas),
                index=cierre.index,
                dtype=float
            )

            ms = (previas + cierre) / periodo

            diferencia = cierre - ms

            if inverso:
                diferencia = -diferencia

            h[f"MM{periodo} semanal"] = (
                np.sign(diferencia)
            )

        for grupo, cols in GRUPOS.items():

            validos = h[cols].notna().all(axis=1)

            alcistas = (
                h[cols] == 1
            ).all(axis=1)

            bajistas = (
                h[cols] == -1
            ).all(axis=1)

            h[grupo] = pd.Series(
                np.where(
                    alcistas, 1,
                    np.where(bajistas, -1, 0)
                ),
                index=h.index
            ).where(validos)

        historicos[nombre] = h
        resultados.append(fila)

    except Exception as e:

        print(f"ERROR {nombre}: {e}")

        errores.append({
            "Mercado": nombre,
            "Error": str(e)
        })

        resultados.append({
            "Mercado": nombre,
            "Ticker": ticker,
            "Fuente": None,
            "Fecha": None,
            "Cotizacion": None,
            **{
                c: "SIN DATOS"
                for c in GRUPOS
            }
        })


# ==========================================
# 5. RESUMEN EQUIPONDERADO
# ==========================================

tabla = pd.DataFrame(resultados)

resumen = []

for grupo in GRUPOS:

    a = int((tabla[grupo] == "ALCISTA").sum())
    b = int((tabla[grupo] == "BAJISTA").sum())
    m = int((tabla[grupo] == "MIXTO").sum())
    s = TOTAL - a - b - m

    resumen.append({
        "Indicador": grupo,
        "Alcistas": a,
        "% Alcistas": round(100*a/TOTAL, 2),
        "Bajistas": b,
        "% Bajistas": round(100*b/TOTAL, 2),
        "Mixtos": m,
        "% Mixtos": round(100*m/TOTAL, 2),
        "Sin datos": s,
        "% Sin datos": round(100*s/TOTAL, 2),
        "Cobertura %": round(
            100*(TOTAL-s)/TOTAL, 2
        ),
        "Saldo neto": round(
            100*(a-b)/TOTAL, 2
        )
    })

resumen = pd.DataFrame(resumen)


# ==========================================
# 6. EVOLUCION HISTORICA
# ==========================================

evolucion = {}

inicio = (
    pd.Timestamp.now()
    - pd.DateOffset(years=5)
)

if historicos:

    for grupo in GRUPOS:

        conjunto = pd.concat(
            {
                nombre: h[grupo]
                for nombre, h in historicos.items()
            },
            axis=1
        ).sort_index()

        conjunto = conjunto.ffill(limit=5)

        cobertura = conjunto.count(axis=1)

        alcistas = conjunto.eq(1).sum(axis=1)
        bajistas = conjunto.eq(-1).sum(axis=1)
        mixtos = conjunto.eq(0).sum(axis=1)

        agregado = pd.DataFrame({
            "Alcistas": alcistas,
            "Bajistas": bajistas,
            "Mixtos": mixtos,
            "% Alcistas": alcistas*100/TOTAL,
            "% Bajistas": bajistas*100/TOTAL,
            "% Mixtos": mixtos*100/TOTAL,
            "Sin datos": TOTAL-cobertura,
            "Cobertura %": cobertura*100/TOTAL,
            "Saldo neto": (
                (alcistas-bajistas)*100/TOTAL
            )
        })

        # Permitir cobertura parcial.
        # Minimo 14 de los 16 indicadores.

        agregado = agregado.loc[
            cobertura >= 14
        ]

        agregado = agregado.loc[inicio:]

        agregado.index.name = "Fecha"

        evolucion[grupo] = agregado


# ==========================================
# 7. COMPARACION TEMPORAL
# ==========================================

comparaciones = {}

for grupo, datos in evolucion.items():

    if datos.empty:
        continue

    ultimo = datos.iloc[-1]

    fecha_actual = datos.index[-1]

    cambios = {}

    for etiqueta, dias in [
        ("Semana anterior", 7),
        ("Mes anterior", 30)
    ]:

        anteriores = datos.loc[
            :fecha_actual-pd.Timedelta(days=dias)
        ]

        if anteriores.empty:
            continue

        previo = anteriores.iloc[-1]

        cambios[etiqueta] = {
            "Fecha": anteriores.index[-1].strftime(
                "%Y-%m-%d"
            ),
            "Cambio alcistas pp": round(
                float(
                    ultimo["% Alcistas"]
                    - previo["% Alcistas"]
                ), 2
            ),
            "Cambio bajistas pp": round(
                float(
                    ultimo["% Bajistas"]
                    - previo["% Bajistas"]
                ), 2
            ),
            "Cambio saldo neto": round(
                float(
                    ultimo["Saldo neto"]
                    - previo["Saldo neto"]
                ), 2
            ),
            "Cobertura actual": float(
                ultimo["Cobertura %"]
            ),
            "Cobertura anterior": float(
                previo["Cobertura %"]
            )
        }

    if len(datos) > 1:

        previo = datos.iloc[-2]

        cambios["Sesion anterior"] = {
            "Fecha": datos.index[-2].strftime(
                "%Y-%m-%d"
            ),
            "Cambio alcistas pp": round(
                float(
                    ultimo["% Alcistas"]
                    - previo["% Alcistas"]
                ), 2
            ),
            "Cambio bajistas pp": round(
                float(
                    ultimo["% Bajistas"]
                    - previo["% Bajistas"]
                ), 2
            ),
            "Cobertura actual": float(
                ultimo["Cobertura %"]
            ),
            "Cobertura anterior": float(
                previo["Cobertura %"]
            )
        }

    comparaciones[grupo] = cambios


# ==========================================
# 8. EXPORTACION JSON
# ==========================================

Path("data").mkdir(exist_ok=True)

detalle = pd.DataFrame(detalle_medias)

salida = {
    "actualizacion_utc": datetime.now(
        timezone.utc
    ).isoformat(),

    "total_indicadores": TOTAL,

    "criterios": {
        "medias": "SMA 50 y 200",
        "temporalidades": [
            "diaria", "semanal"
        ],
        "Oro": "normal",
        "ponderacion": "equiponderada",
        "semana_en_curso": True
    },

    "mercados": json.loads(
        tabla.to_json(orient="records")
    ),

    "resumen": json.loads(
        resumen.to_json(orient="records")
    ),

    "detalle_medias": json.loads(
        detalle.to_json(orient="records")
    ),

    "comparaciones": comparaciones,

    "errores": errores
}

with open(
    "data/amplitud_mercado.json",
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        salida,
        f,
        ensure_ascii=False,
        indent=2
    )

# Historico independiente

historico_json = {}

for grupo, datos in evolucion.items():

    historico_json[grupo] = json.loads(
        datos.reset_index().to_json(
            orient="records",
            date_format="iso"
        )
    )

with open(
    "data/historico.json",
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        historico_json,
        f,
        ensure_ascii=False,
        separators=(",", ":")
    )

tabla.to_csv(
    "data/mercados.csv",
    index=False
)

resumen.to_csv(
    "data/resumen.csv",
    index=False
)

print("\nRESUMEN GLOBAL")
print(resumen.to_string(index=False))

print("\nERRORES:")
print(errores)

print("\nPROCESO FINALIZADO")
