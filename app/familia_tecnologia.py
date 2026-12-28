"""Familia «Tecnología y microchips» (2026-11-24).

Datos para `acciones.FAMILIAS`: toda la cadena de valor de los semiconductores (diseño de GPUs/CPUs/ASICs, memoria,
analógicos, fundiciones, litografía y equipos de fabricación, software EDA) más nube, plataformas de IA, software
empresarial, ciberseguridad y fondos (ETFs) del sector. Cada símbolo se comprobó contra Yahoo Finance (precio y al
menos 20 sesiones de historia) antes de incluirlo y no repite ningún símbolo de `sp500` ni de `energia`.

`nucleo` son las empresas principales que entran en la lista con alertas y pronóstico diario de la IA. El resto
queda en el grupo plegable «💻 Tecnología y microchips» (sin alertas de movimiento ni IA diaria).
"""

NUCLEO = ["NVDA", "TSM", "ASML", "AMD", "AVGO", "MSFT", "AAPL", "GOOGL"]


def _g(titulo, defecto, notas, simbolos):
    """Un grupo: cada símbolo lleva su nota propia o, si no, la del grupo."""
    return (titulo, [(s, notas.get(s) or defecto) for s in simbolos])


GRUPOS = [
    _g("⭐ Núcleo de tecnología y microchips", "", {
        "NVDA": "NVIDIA: líder mundial en GPUs de centros de datos, CUDA e infraestructura de inteligencia artificial.",
        "TSM": "TSMC: mayor fundición independiente de semiconductores avanzados del mundo (fabrica para NVIDIA, Apple, AMD).",
        "ASML": "ASML: monopolio mundial en máquinas de litografía ultravioleta extrema (EUV) para chips de última generación.",
        "AMD": "AMD: diseña CPUs (EPYC/Ryzen) y GPUs aceleradoras de IA (Instinct); principal rival de NVIDIA e Intel.",
        "AVGO": "Broadcom: chips personalizados de IA (ASICs), conmutación de redes de alta velocidad y software empresarial.",
        "MSFT": "Microsoft: nube Azure, software empresarial (Office/Windows) y alianza estratégica en inteligencia artificial.",
        "AAPL": "Apple: ecosistema iPhone/Mac/servicios y diseño propio de procesadores Apple Silicon.",
        "GOOGL": "Alphabet (Google): buscador, nube Google Cloud, chips propios TPU y modelos Gemini.",
    }, NUCLEO),

    _g("🧠 Diseño de chips: CPUs, GPUs, memoria y analógicos", "Fabricante o diseñador de semiconductores.", {
        "INTC": "Intel: procesadores x86 para PC y servidores, con apuesta propia de fundición en EE. UU. y Europa.",
        "QCOM": "Qualcomm: procesadores Snapdragon para móviles, módems 5G y chips para vehículos y PCs con IA.",
        "ARM": "Arm Holdings: arquitectura de procesadores de bajo consumo presente en casi todos los teléfonos y chips de borde.",
        "MU": "Micron Technology: memoria DRAM, NAND y memoria de alto ancho de banda (HBM) clave para GPUs de IA.",
        "MRVL": "Marvell Technology: chips de conectividad óptica, almacenamiento y aceleradores personalizados para centros de datos.",
        "TXN": "Texas Instruments: líder mundial en semiconductores analógicos y embebidos para industria y automóviles.",
        "ADI": "Analog Devices: semiconductores analógicos de precisión y conversión de señales.",
        "NXPI": "NXP Semiconductors: microcontroladores y chips para automoción, pagos sin contacto e industria.",
        "MCHP": "Microchip Technology: microcontroladores y chips analógicos para aplicaciones industriales.",
        "ON": "ON Semiconductor (onsemi): semiconductores de potencia (carburo de silicio) y sensores para vehículos eléctricos.",
        "MPWR": "Monolithic Power Systems: gestión eficiente de energía en placas de centros de datos e industria.",
        "SWKS": "Skyworks Solutions: semiconductores de radiofrecuencia para conectividad móvil y Wi-Fi.",
        "STM": "STMicroelectronics: microcontroladores, sensores MEMS y carburo de silicio (Europa).",
        "IFX.DE": "Infineon Technologies: líder europeo en chips de potencia para automoción, industria y renovables.",
        "005930.KS": "Samsung Electronics: mayor fabricante de memorias DRAM/NAND, fundición y electrónica de Corea del Sur.",
        "000660.KS": "SK Hynix: líder en memoria HBM3E usada junto a las GPUs de inteligencia artificial.",
        "2454.TW": "MediaTek: gran diseñador taiwanés de procesadores móviles, redes Wi-Fi y chips de consumo.",
        "6723.T": "Renesas Electronics: microcontroladores japoneses clave en la industria automotriz mundial.",
        "6758.T": "Sony Group: líder mundial en sensores de imagen CMOS además de entretenimiento y consolas.",
    }, ["INTC", "QCOM", "ARM", "MU", "MRVL", "TXN", "ADI", "NXPI", "MCHP", "ON", "MPWR", "SWKS",
        "STM", "IFX.DE", "005930.KS", "000660.KS", "2454.TW", "6723.T", "6758.T"]),

    _g("🏭 Fundiciones, equipos de fabricación y empaquetado", "Proveedor de equipos o manufactura para fábricas de chips.", {
        "AMAT": "Applied Materials: mayor proveedor estadounidense de equipos para deposición y fabricación de obleas.",
        "LRCX": "Lam Research: equipos de grabado y deposición esenciales para memorias 3D y lógica avanzada.",
        "KLAC": "KLA: inspección y metrología de defectos en obleas de silicio a escala nanométrica.",
        "TER": "Teradyne: equipos automatizados de prueba de semiconductores y robótica industrial.",
        "ENTG": "Entegris: materiales ultrapuros, filtros químicos y manejo de obleas para salas limpias.",
        "ONTO": "Onto Innovation: metrología óptica e inspección para empaquetado avanzado de chips de IA.",
        "ACLS": "Axcelis Technologies: sistemas de implantación de iones para fabricación de semiconductores.",
        "AMKR": "Amkor Technology: ensamblaje y prueba subcontratada (OSAT) y empaquetado avanzado.",
        "2303.TW": "UMC: segunda fundición pura de Taiwán, enfocada en nodos maduros y especializados.",
        "3711.TW": "ASE Technology: mayor empresa del mundo de ensamblaje, empaquetado y prueba de chips (OSAT).",
        "8035.T": "Tokyo Electron: gigante japonés de equipos de recubrimiento, revelado y grabado de obleas.",
        "6857.T": "Advantest: líder mundial en probadores automáticos de chips complejos de IA y memoria.",
        "6146.T": "Disco Corporation: sierras y pulidoras de precisión para cortar y adelgazar obleas de silicio.",
        "6920.T": "Lasertec: sistemas de inspección de máscaras EUV sin rival directo en litografía extrema.",
        "6526.T": "Socionext: diseñador japonés de chips personalizados (SoC) sin fábrica propia.",
        "BESI.AS": "BE Semiconductor (Besi): líder en equipos de empaquetado avanzado y unión híbrida de chiplets.",
        "ASM.AS": "ASM International: especialista neerlandesa en deposición de capas atómicas (ALD) para transistores.",
        "0981.HK": "SMIC: mayor fundición de semiconductores de China continental.",
    }, ["AMAT", "LRCX", "KLAC", "TER", "ENTG", "ONTO", "ACLS", "AMKR", "2303.TW", "3711.TW",
        "8035.T", "6857.T", "6146.T", "6920.T", "6526.T", "BESI.AS", "ASM.AS", "0981.HK"]),

    _g("📐 Software de diseño de chips (EDA) y propiedad intelectual", "Herramientas o licencias para diseñar circuitos integrados.", {
        "SNPS": "Synopsys: principal software EDA del mundo para diseñar y verificar chips avanzados e IP.",
        "CDNS": "Cadence Design Systems: software EDA y simulación multifísica para diseño de semiconductores.",
        "CEVA": "CEVA: licenciamiento de propiedad intelectual (DSP, IA y conectividad inalámbrica) para chips.",
        "RMBS": "Rambus: propiedad intelectual y chips de interfaz de memoria de alta velocidad para servidores.",
    }, ["SNPS", "CDNS", "CEVA", "RMBS"]),

    _g("☁️ Nube, centros de datos, plataformas de IA y hardware", "Plataforma tecnológica o infraestructura de cómputo.", {
        "AMZN": "Amazon: mayor proveedor de nube (AWS) con chips propios Graviton/Trainium y comercio electrónico.",
        "META": "Meta Platforms: infraestructura masiva de IA abierta (Llama), redes sociales y realidad mixta.",
        "ORCL": "Oracle: bases de datos empresariales y expansión acelerada de nube OCI para entrenamiento de IA.",
        "IBM": "IBM: nube híbrida, Red Hat, mainframes y computación cuántica.",
        "PLTR": "Palantir: plataformas de datos e inteligencia artificial operativa para empresas y defensa.",
        "SNOW": "Snowflake: plataforma en la nube para almacenamiento, analítica e IA sobre datos empresariales.",
        "SMCI": "Super Micro Computer: servidores optimizados con refrigeración líquida para racks de GPUs.",
        "ANET": "Arista Networks: conmutadores Ethernet de ultra alta velocidad para clústeres de IA y nube.",
        "CSCO": "Cisco Systems: redes corporativas, enrutadores y ciberseguridad (incluye Splunk).",
        "HPE": "Hewlett Packard Enterprise: servidores, supercómputo y redes empresariales.",
        "DELL": "Dell Technologies: servidores para IA, almacenamiento empresarial y PCs.",
        "0700.HK": "Tencent: gigante chino de videojuegos, WeChat, nube e inteligencia artificial.",
        "9988.HK": "Alibaba: nube líder en China, comercio electrónico y modelos propios de IA (Qwen).",
        "9984.T": "SoftBank Group: inversor tecnológico japonés y accionista mayoritario de Arm.",
    }, ["AMZN", "META", "ORCL", "IBM", "PLTR", "SNOW", "SMCI", "ANET", "CSCO", "HPE", "DELL",
        "0700.HK", "9988.HK", "9984.T"]),

    _g("🛡️ Software empresarial, comercio digital y ciberseguridad", "Software en la nube o ciberseguridad.", {
        "CRM": "Salesforce: software CRM líder mundial con agentes autónomos empresariales.",
        "NOW": "ServiceNow: automatización de flujos de trabajo y TI para grandes corporaciones.",
        "ADBE": "Adobe: herramientas creativas y documentales potenciadas por IA generativa.",
        "INTU": "Intuit: software financiero, contable y fiscal para pymes y personas.",
        "SAP": "SAP: software ERP alemán que gestiona operaciones de las mayores empresas del mundo.",
        "PANW": "Palo Alto Networks: líder en ciberseguridad de redes, nube y operaciones de seguridad.",
        "CRWD": "CrowdStrike: protección de terminales (EDR) y defensa en la nube impulsada por IA.",
        "FTNT": "Fortinet: firewalls con chips de seguridad propios (ASIC) y redes seguras.",
        "ZS": "Zscaler: seguridad de acceso a la nube bajo arquitectura Zero Trust.",
        "NET": "Cloudflare: red global de distribución, ciberseguridad y cómputo sin servidor en el borde.",
        "DDOG": "Datadog: observabilidad, monitoreo y seguridad en tiempo real de infraestructura en la nube.",
        "MDB": "MongoDB: base de datos documental moderna para aplicaciones e IA.",
        "SHOP": "Shopify: infraestructura tecnológica de comercio electrónico para millones de marcas.",
        "MELI": "Mercado Libre: mayor plataforma tecnológica de comercio electrónico y pagos digitales de América Latina.",
    }, ["CRM", "NOW", "ADBE", "INTU", "SAP", "PANW", "CRWD", "FTNT", "ZS", "NET", "DDOG", "MDB", "SHOP", "MELI"]),

    _g("📊 Fondos (ETFs) de microchips y tecnología", "ETF temático de semiconductores o tecnología.", {
        "SMH": "VanEck Semiconductor ETF: muy concentrado en los líderes mundiales de chips (NVIDIA, TSMC, Broadcom).",
        "SOXX": "iShares Semiconductor ETF: índice amplio de empresas estadounidenses de semiconductores.",
        "XLK": "Technology Select Sector SPDR: las tecnológicas del índice S&P 500.",
        "VGT": "Vanguard Information Technology ETF: cobertura amplia de tecnología de EE. UU. con bajas comisiones.",
        "IGV": "iShares Expanded Tech-Software ETF: canasta enfocada en empresas de software de Norteamérica.",
        "CIBR": "First Trust NASDAQ Cybersecurity ETF: empresas especializadas en ciberseguridad.",
        "BOTZ": "Global X Robotics & AI ETF: robótica industrial, automatización e inteligencia artificial.",
    }, ["SMH", "SOXX", "XLK", "VGT", "IGV", "CIBR", "BOTZ"]),
]

FAMILIA = {
    "clave": "tecnologia",
    "icono": "💻",
    "nombre": "Tecnología y microchips",
    "descripcion": ("Toda la cadena de semiconductores (GPUs, CPUs, memoria, fundiciones, litografía, equipos y software EDA), "
                    "nube, plataformas de IA, ciberseguridad y sus ETFs. El núcleo entra con alertas y pronóstico diario; "
                    "el resto queda en el grupo plegable «💻 Tecnología y microchips» sin saturar la pantalla ni la GPU."),
    "ancla": None,
    "nucleo": NUCLEO,
    "grupos": GRUPOS,
}
