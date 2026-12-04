import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from lxml import etree
import xmlschema

NS_ANS = "http://www.ans.gov.br/padroes/tiss/schemas"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NSMAP = {"ans": NS_ANS, "xsi": NS_XSI}


def tag_ans(nome: str) -> str:
    return f"{{{NS_ANS}}}{nome}"


def obter_caminho_config() -> str:
    base_dir = os.environ.get("APPDATA") or os.path.expanduser("~")
    pasta_cfg = os.path.join(base_dir, "GeradorRecursoGlosaTISS")
    os.makedirs(pasta_cfg, exist_ok=True)
    return os.path.join(pasta_cfg, "config.json")


def carregar_config() -> dict:
    caminho = obter_caminho_config()
    if os.path.exists(caminho):
        try:
            with open(caminho, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def salvar_config(dados: dict) -> None:
    caminho = obter_caminho_config()
    cfg_atual = carregar_config()
    cfg_atual.update(dados)
    try:
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(cfg_atual, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def obter_diretorio_app() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def sanear_iso8859_1(texto: str) -> str:
    """Garante que nenhum caractere vire entidade XML (&#...;) na serialização ISO-8859-1."""
    if not texto:
        return ""
    return (
        texto.replace("ł", "3")
        .replace("–", "-")
        .replace("—", "-")
        .replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .strip()
        .encode("iso-8859-1", errors="ignore")
        .decode("iso-8859-1")
    )


def calcular_hash_tiss_dos_bytes(xml_bytes_sem_epilogo: bytes) -> str:
    """
    Concatena os valores das tags folha em ordem documental, exceto o epílogo, e calcula o MD5 em UTF-8.
    """
    root_final = etree.fromstring(xml_bytes_sem_epilogo)
    textos = []
    tag_epilogo = tag_ans("epilogo")
    for elem in root_final.iter():
        if elem.tag == tag_epilogo or any(anc.tag == tag_epilogo for anc in elem.iterancestors()):
            continue
        if len(elem) == 0 and elem.text is not None:
            textos.append(elem.text)

    concatenado = "".join(textos)
    return hashlib.md5(concatenado.encode("utf-8")).hexdigest()


def ler_xml_tiss(xml_path: str) -> dict:
    """
    Lê XML SP-SADT ou Resumo de Internação e retorna dados do cabeçalho e lista de itens.
    """
    tree = etree.parse(xml_path)
    root = tree.getroot()

    cab = root.find(tag_ans("cabecalho"))
    if cab is None:
        raise ValueError(f"Arquivo XML inválido ({os.path.basename(xml_path)}): tag <ans:cabecalho> não encontrada.")

    cod_prestador = cab.findtext(f".//{tag_ans('codigoPrestadorNaOperadora')}") or ""
    registro_ans = cab.findtext(f".//{tag_ans('registroANS')}") or ""
    versao_padrao = cab.findtext(tag_ans("Padrao")) or "4.01.00"
    lote_original = root.findtext(f".//{tag_ans('numeroLote')}") or ""
    nome_arquivo = os.path.basename(xml_path)

    itens_encontrados = []

    for tipo_guia in ["guiaSP-SADT", "guiaResumoInternacao"]:
        for guia in root.findall(f".//{tag_ans(tipo_guia)}"):
            num_guia_prestador = guia.findtext(f".//{tag_ans('numeroGuiaPrestador')}") or ""
            num_guia_operadora = guia.findtext(f".//{tag_ans('numeroGuiaOperadora')}") or ""
            senha = guia.findtext(f".//{tag_ans('senha')}") or ""

            # 1. Procedimentos Executados (reinicia contagem por guia)
            procs = guia.findall(f".//{tag_ans('procedimentoExecutado')}")
            for idx, proc in enumerate(procs, start=1):
                itens_encontrados.append({
                    "arquivo_origem": nome_arquivo,
                    "codigo_prestador": cod_prestador,
                    "registro_ans": registro_ans,
                    "versao_padrao": versao_padrao,
                    "lote_original": lote_original,
                    "tipo_guia": "SP-SADT" if tipo_guia == "guiaSP-SADT" else "Resumo Internação",
                    "numero_guia_prestador": num_guia_prestador,
                    "numero_guia_operadora": num_guia_operadora,
                    "senha": senha,
                    "sequencial": proc.findtext(tag_ans("sequencialItem")) or str(idx),
                    "data_execucao": proc.findtext(tag_ans("dataExecucao")) or "",
                    "codigo_tabela": proc.findtext(f".//{tag_ans('codigoTabela')}") or "",
                    "codigo_item": proc.findtext(f".//{tag_ans('codigoProcedimento')}") or "",
                    "descricao": sanear_iso8859_1(proc.findtext(f".//{tag_ans('descricaoProcedimento')}") or ""),
                    "valor_total": proc.findtext(tag_ans("valorTotal")) or "0.00",
                })

            # 2. Outras Despesas (Materiais / Medicamentos / Taxas)
            offset_guia = len(procs)
            for idx, desp in enumerate(guia.findall(f".//{tag_ans('servicosExecutados')}"), start=offset_guia + 1):
                itens_encontrados.append({
                    "arquivo_origem": nome_arquivo,
                    "codigo_prestador": cod_prestador,
                    "registro_ans": registro_ans,
                    "versao_padrao": versao_padrao,
                    "lote_original": lote_original,
                    "tipo_guia": "SP-SADT" if tipo_guia == "guiaSP-SADT" else "Resumo Internação",
                    "numero_guia_prestador": num_guia_prestador,
                    "numero_guia_operadora": num_guia_operadora,
                    "senha": senha,
                    "sequencial": desp.findtext(tag_ans("sequencialItem")) or str(idx),
                    "data_execucao": desp.findtext(tag_ans("dataExecucao")) or "",
                    "codigo_tabela": desp.findtext(tag_ans("codigoTabela")) or "",
                    "codigo_item": desp.findtext(tag_ans("codigoProcedimento")) or "",
                    "descricao": sanear_iso8859_1(desp.findtext(tag_ans("descricaoProcedimento")) or ""),
                    "valor_total": desp.findtext(tag_ans("valorTotal")) or "0.00",
                })

    if not itens_encontrados:
        raise ValueError(f"Nenhuma guia SP-SADT ou Resumo de Internação com itens foi encontrada em {nome_arquivo}.")

    return {
        "codigo_prestador": cod_prestador,
        "registro_ans": registro_ans,
        "versao_padrao": versao_padrao,
        "lote_original": lote_original,
        "itens": itens_encontrados,
    }


def validar_contra_xsd(root: etree._Element, xsd_dir_ou_zip: str, versao_xsd: str) -> str:
    """
    Valida a árvore XML contra o schema XSD da ANS (pasta ou arquivo .zip).
    """
    if not xsd_dir_ou_zip or not os.path.exists(xsd_dir_ou_zip):
        return "Aviso: Pasta/ZIP de schemas ANS não informado; validação XSD ignorada."

    nome_xsd = f"tissV{versao_xsd}.xsd"
    pasta_schemas = xsd_dir_ou_zip

    if xsd_dir_ou_zip.lower().endswith(".zip") and os.path.isfile(xsd_dir_ou_zip):
        base_cache = os.environ.get("APPDATA") or os.path.dirname(os.path.abspath(xsd_dir_ou_zip))
        pasta_schemas = os.path.join(base_cache, "GeradorRecursoGlosaTISS", "_schemas_ans_cache")
        os.makedirs(pasta_schemas, exist_ok=True)
        with zipfile.ZipFile(xsd_dir_ou_zip, "r") as zf:
            zf.extractall(pasta_schemas)

    caminho_xsd = None
    for raiz, _, arquivos in os.walk(pasta_schemas):
        if nome_xsd in arquivos:
            caminho_xsd = os.path.join(raiz, nome_xsd)
            break

    if not caminho_xsd:
        return f"Aviso: Schema {nome_xsd} não localizado dentro de {os.path.basename(xsd_dir_ou_zip)}."

    schema = xmlschema.XMLSchema(caminho_xsd)
    schema.validate(etree.tostring(root, encoding="unicode"))
    return f"Validado com sucesso no XSD oficial ({nome_xsd})."


def construir_xml_recurso(
    dados_origem: dict,
    itens_selecionados: list[dict],
    configs_guias: dict,
    numero_lote: str,
    numero_protocolo: str,
    sequencial_transacao: str,
    numero_guia_recurso: str,
    nome_operadora: str,
    codigo_glosa_padrao: str,
    justificativa_padrao: str,
    xsd_path: str,
) -> tuple[bytes, str, str]:
    """
    Monta o XML TISS RECURSO_GLOSA na sequência exata do ctm_recursoGlosa,
    valida no XSD e retorna (bytes_xml, hash_md5, status_xsd).
    """
    agora = datetime.now()
    versao_xsd = sanear_iso8859_1(dados_origem["versao_padrao"]).replace(".", "_")

    root = etree.Element(
        tag_ans("mensagemTISS"),
        nsmap=NSMAP,
        attrib={
            f"{{{NS_XSI}}}schemaLocation": (
                f"{NS_ANS} http://www.ans.gov.br/padroes/tiss/schemas/tissV{versao_xsd}.xsd"
            )
        },
    )

    # 1. Cabeçalho
    cab = etree.SubElement(root, tag_ans("cabecalho"))
    id_trans = etree.SubElement(cab, tag_ans("identificacaoTransacao"))
    etree.SubElement(id_trans, tag_ans("tipoTransacao")).text = "RECURSO_GLOSA"
    etree.SubElement(id_trans, tag_ans("sequencialTransacao")).text = sanear_iso8859_1(sequencial_transacao)
    etree.SubElement(id_trans, tag_ans("dataRegistroTransacao")).text = agora.strftime("%Y-%m-%d")
    etree.SubElement(id_trans, tag_ans("horaRegistroTransacao")).text = agora.strftime("%H:%M:%S")

    origem = etree.SubElement(cab, tag_ans("origem"))
    id_prest = etree.SubElement(origem, tag_ans("identificacaoPrestador"))
    etree.SubElement(id_prest, tag_ans("codigoPrestadorNaOperadora")).text = sanear_iso8859_1(dados_origem["codigo_prestador"])

    destino = etree.SubElement(cab, tag_ans("destino"))
    etree.SubElement(destino, tag_ans("registroANS")).text = sanear_iso8859_1(dados_origem["registro_ans"])
    etree.SubElement(cab, tag_ans("Padrao")).text = sanear_iso8859_1(dados_origem["versao_padrao"])

    # 2. Corpo Recurso de Glosa (sequência estrita ctm_recursoGlosa)
    ppo = etree.SubElement(root, tag_ans("prestadorParaOperadora"))
    rec_glosa = etree.SubElement(ppo, tag_ans("recursoGlosa"))
    guia_rec = etree.SubElement(rec_glosa, tag_ans("guiaRecursoGlosa"))

    etree.SubElement(guia_rec, tag_ans("registroANS")).text = sanear_iso8859_1(dados_origem["registro_ans"])
    etree.SubElement(guia_rec, tag_ans("numeroGuiaRecGlosaPrestador")).text = sanear_iso8859_1(numero_guia_recurso)
    etree.SubElement(guia_rec, tag_ans("nomeOperadora")).text = sanear_iso8859_1(nome_operadora)[:70]
    etree.SubElement(guia_rec, tag_ans("objetoRecurso")).text = "2"  # 1=Protocolo, 2=Guia

    dados_cont = etree.SubElement(guia_rec, tag_ans("dadosContratado"))
    etree.SubElement(dados_cont, tag_ans("codigoPrestadorNaOperadora")).text = sanear_iso8859_1(dados_origem["codigo_prestador"])

    etree.SubElement(guia_rec, tag_ans("numeroLote")).text = sanear_iso8859_1(numero_lote)
    etree.SubElement(guia_rec, tag_ans("numeroProtocolo")).text = sanear_iso8859_1(numero_protocolo)

    opcao_rec = etree.SubElement(guia_rec, tag_ans("opcaoRecurso"))

    # Agrupa itens por número de guia de origem
    guias_agrupadas = {}
    for item in itens_selecionados:
        chave_guia = item["numero_guia_prestador"]
        guias_agrupadas.setdefault(chave_guia, []).append(item)

    valor_total_recursado = 0.0

    for num_guia_origem, lista_itens in guias_agrupadas.items():
        cfg = configs_guias.get(num_guia_origem, {})
        cod_glosa = sanear_iso8859_1(cfg.get("cod_glosa") or codigo_glosa_padrao)
        justificativa = sanear_iso8859_1(
            cfg.get("justificativa") or justificativa_padrao
        )

        rec_guia = etree.SubElement(opcao_rec, tag_ans("recursoGuia"))
        etree.SubElement(rec_guia, tag_ans("numeroGuiaOrigem")).text = sanear_iso8859_1(num_guia_origem)
        senha_guia = sanear_iso8859_1(lista_itens[0].get("senha", ""))
        if senha_guia:
            etree.SubElement(rec_guia, tag_ans("senha")).text = senha_guia

        opcao_item = etree.SubElement(rec_guia, tag_ans("opcaoRecursoGuia"))

        for item in lista_itens:
            rec_item = etree.SubElement(opcao_item, tag_ans("itensGuia"))
            etree.SubElement(rec_item, tag_ans("sequencialItem")).text = sanear_iso8859_1(str(item["sequencial"]))
            etree.SubElement(rec_item, tag_ans("dataInicio")).text = sanear_iso8859_1(item["data_execucao"])

            proc_rec = etree.SubElement(rec_item, tag_ans("procRecurso"))
            etree.SubElement(proc_rec, tag_ans("codigoTabela")).text = sanear_iso8859_1(item["codigo_tabela"])
            etree.SubElement(proc_rec, tag_ans("codigoProcedimento")).text = sanear_iso8859_1(item["codigo_item"])
            etree.SubElement(proc_rec, tag_ans("descricaoProcedimento")).text = sanear_iso8859_1(item["descricao"])

            etree.SubElement(rec_item, tag_ans("codGlosaItem")).text = cod_glosa
            val = float(item["valor_total"])
            etree.SubElement(rec_item, tag_ans("valorRecursado")).text = f"{val:.2f}"
            etree.SubElement(rec_item, tag_ans("justificativaItem")).text = justificativa

            valor_total_recursado += val

    etree.SubElement(guia_rec, tag_ans("valorTotalRecursado")).text = f"{valor_total_recursado:.2f}"
    etree.SubElement(guia_rec, tag_ans("dataRecurso")).text = agora.strftime("%Y-%m-%d")

    # 3. Serializa em ISO-8859-1 sem epílogo para extrair o hash exato dos bytes finais
    xml_sem_epilogo = etree.tostring(
        root,
        xml_declaration=True,
        encoding="ISO-8859-1",
        pretty_print=True,
    )
    hash_calculado = calcular_hash_tiss_dos_bytes(xml_sem_epilogo)

    # 4. Adiciona Epílogo e serializa o arquivo final em árvore (pretty_print=True)
    epilogo = etree.SubElement(root, tag_ans("epilogo"))
    etree.SubElement(epilogo, tag_ans("hash")).text = hash_calculado

    # 5. Validação contra o schema XSD da ANS
    status_xsd = validar_contra_xsd(root, xsd_path, versao_xsd)

    xml_bytes = etree.tostring(
        root,
        xml_declaration=True,
        encoding="ISO-8859-1",
        pretty_print=True,
    )
    return xml_bytes, hash_calculado, status_xsd


class ModalEditarGuia(tk.Toplevel):
    """Janela modal para editar parâmetros individuais de uma guia de prestador."""

    def __init__(self, parent, guia_num: str, config_atual: dict, on_save):
        super().__init__(parent)
        self.title(f"Editar Parâmetros - Guia {guia_num}")
        self.geometry("540x290")
        self.configure(bg="#FFFFFF")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        self.on_save = on_save

        frm = ttk.Frame(self, padding=16, style="Card.TFrame")
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text=f"Guia do Prestador: {guia_num}", font=("Segoe UI", 10, "bold"), style="Card.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )

        ttk.Label(frm, text="Nº Lote:", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        self.var_lote = tk.StringVar(value=config_atual.get("lote", ""))
        ttk.Entry(frm, textvariable=self.var_lote, width=30).grid(row=1, column=1, sticky="ew", pady=4)

        ttk.Label(frm, text="Nº Protocolo Operadora:", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        self.var_protocolo = tk.StringVar(value=config_atual.get("protocolo", ""))
        ttk.Entry(frm, textvariable=self.var_protocolo, width=30).grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(frm, text="Nº Guia Recurso Prestador:", style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=4)
        self.var_guia_rec = tk.StringVar(value=config_atual.get("guia_recurso", ""))
        ttk.Entry(frm, textvariable=self.var_guia_rec, width=30).grid(row=3, column=1, sticky="ew", pady=4)

        ttk.Label(frm, text="Código Glosa (ANS):", style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=4)
        self.var_glosa = tk.StringVar(value=config_atual.get("cod_glosa", "1403"))
        ttk.Entry(frm, textvariable=self.var_glosa, width=30).grid(row=4, column=1, sticky="ew", pady=4)

        ttk.Label(frm, text="Justificativa:", style="Card.TLabel").grid(row=5, column=0, sticky="w", pady=4)
        self.var_just = tk.StringVar(value=config_atual.get("justificativa", ""))
        ttk.Entry(frm, textvariable=self.var_just, width=45).grid(row=5, column=1, sticky="ew", pady=4)

        frm.columnconfigure(1, weight=1)

        btns = ttk.Frame(frm, style="Card.TFrame")
        btns.grid(row=6, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Cancelar", style="Secondary.TButton", command=self.destroy).pack(side="left", padx=6)
        ttk.Button(btns, text="Salvar Alterações", style="Primary.TButton", command=self._salvar).pack(side="left")

    def _salvar(self):
        self.on_save({
            "lote": self.var_lote.get().strip(),
            "protocolo": self.var_protocolo.get().strip(),
            "guia_recurso": self.var_guia_rec.get().strip(),
            "cod_glosa": self.var_glosa.get().strip(),
            "justificativa": self.var_just.get().strip(),
        })
        self.destroy()


class AppRecursoGlosaTISS(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gerador de Recurso de Glosa TISS (ANS / FacPlan)")
        self.geometry("1120x750")
        self.configure(bg="#F8F9FA")

        self.dados_origem = None
        self.selecionados = set()
        self.configs_guias: dict[str, dict] = {}

        self._configurar_estilos()
        self._construir_interface()
        self._detectar_zip_schema_local()

    def _configurar_estilos(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background="#F8F9FA")
        style.configure("Card.TFrame", background="#FFFFFF", relief="solid", borderwidth=1)
        style.configure("TLabel", background="#F8F9FA", foreground="#1E293B", font=("Segoe UI", 9))
        style.configure("Card.TLabel", background="#FFFFFF", foreground="#1E293B", font=("Segoe UI", 9))
        style.configure("Header.TLabel", background="#F8F9FA", foreground="#0F172A", font=("Segoe UI", 13, "bold"))
        style.configure("Primary.TButton", background="#2563EB", foreground="#FFFFFF", font=("Segoe UI", 9, "bold"), padding=6)
        style.map("Primary.TButton", background=[("active", "#1D4ED8")])
        style.configure("Secondary.TButton", background="#E2E8F0", foreground="#0F172A", font=("Segoe UI", 9), padding=5)
        style.configure("Treeview", font=("Segoe UI", 9), rowheight=26, background="#FFFFFF", fieldbackground="#FFFFFF")
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), background="#E2E8F0", foreground="#0F172A")

    def _construir_interface(self):
        container = ttk.Frame(self, padding=16)
        container.pack(fill="both", expand=True)

        ttk.Label(
            container,
            text="Gerador de XML - Recurso de Glosa TISS (SP-SADT / Resumo Internação)",
            style="Header.TLabel",
        ).pack(anchor="w", pady=(0, 12))

        # --- Bloco 1: Seleção de Arquivos ---
        card_arquivos = ttk.Frame(container, style="Card.TFrame", padding=12)
        card_arquivos.pack(fill="x", pady=(0, 10))

        row1 = ttk.Frame(card_arquivos, style="Card.TFrame")
        row1.pack(fill="x", pady=3)
        ttk.Label(row1, text="XML(s) Original(is) (SADT / Internação):", width=32, style="Card.TLabel").pack(side="left")
        self.var_xml_path = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_xml_path, state="readonly").pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row1, text="Selecionar XML(s)...", style="Primary.TButton", command=self.selecionar_xml).pack(side="left")

        row2 = ttk.Frame(card_arquivos, style="Card.TFrame")
        row2.pack(fill="x", pady=3)
        ttk.Label(row2, text="Schemas ANS (.zip ou pasta):", width=32, style="Card.TLabel").pack(side="left")
        self.var_xsd_path = tk.StringVar()
        self.entry_xsd = ttk.Entry(row2, textvariable=self.var_xsd_path)
        self.entry_xsd.pack(side="left", fill="x", expand=True, padx=6)
        self.entry_xsd.bind("<FocusOut>", lambda _e: self._persistir_caminho_xsd())
        ttk.Button(row2, text="Selecionar ZIP...", style="Secondary.TButton", command=self.selecionar_xsd).pack(side="left")

        # --- Bloco 2: Parâmetros do Recurso ---
        card_params = ttk.Frame(container, style="Card.TFrame", padding=12)
        card_params.pack(fill="x", pady=(0, 10))

        grid_p = ttk.Frame(card_params, style="Card.TFrame")
        grid_p.pack(fill="x")

        # Linha 0: Sequencial Transação | Nº Lote | Nº Protocolo
        ttk.Label(grid_p, text="Sequencial Transação:", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.var_sequencial = tk.StringVar(value="5055")
        ttk.Entry(grid_p, textvariable=self.var_sequencial, width=16).grid(row=0, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(grid_p, text="Nº Lote (XML):", style="Card.TLabel").grid(row=0, column=2, sticky="w", padx=(14, 4), pady=3)
        self.var_lote = tk.StringVar()
        ttk.Entry(grid_p, textvariable=self.var_lote, width=16).grid(row=0, column=3, sticky="w", padx=4, pady=3)

        ttk.Label(grid_p, text="Nº Protocolo Operadora:", style="Card.TLabel").grid(row=0, column=4, sticky="w", padx=(14, 4), pady=3)
        self.var_protocolo = tk.StringVar()
        ttk.Entry(grid_p, textvariable=self.var_protocolo, width=22).grid(row=0, column=5, sticky="w", padx=4, pady=3)

        # Linha 1: Nº Guia Recurso | Código Glosa | Nome Operadora
        ttk.Label(grid_p, text="Nº Guia Recurso:", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.var_guia_recurso = tk.StringVar()
        ttk.Entry(grid_p, textvariable=self.var_guia_recurso, width=22).grid(row=1, column=1, sticky="w", padx=4, pady=3)

        ttk.Label(grid_p, text="Código Glosa (ANS):", style="Card.TLabel").grid(row=1, column=2, sticky="w", padx=(14, 4), pady=3)
        self.var_cod_glosa = tk.StringVar(value="1403")
        ttk.Entry(grid_p, textvariable=self.var_cod_glosa, width=16).grid(row=1, column=3, sticky="w", padx=4, pady=3)

        ttk.Label(grid_p, text="Nome Operadora:", style="Card.TLabel").grid(row=1, column=4, sticky="w", padx=(14, 4), pady=3)
        self.var_operadora = tk.StringVar(value="IPASGO SAUDE")
        ttk.Entry(grid_p, textvariable=self.var_operadora, width=22).grid(row=1, column=5, sticky="w", padx=4, pady=3)

        # Linha 2: Justificativa em largura total + botão aplicar em lote
        ttk.Label(grid_p, text="Justificativa:", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=4, pady=3)
        self.var_justificativa = tk.StringVar(
            value="Item devidamente autorizado na senha informada conforme documentacao anexa."
        )
        ttk.Entry(grid_p, textvariable=self.var_justificativa).grid(row=2, column=1, columnspan=4, sticky="ew", padx=4, pady=3)

        ttk.Button(
            grid_p,
            text="Aplicar em Todas as Guias",
            style="Secondary.TButton",
            command=self.aplicar_em_lote_nas_guias,
        ).grid(row=2, column=5, sticky="e", padx=4, pady=3)
        grid_p.columnconfigure(4, weight=1)

        # --- Bloco 3: Abas (Itens e Guias Agrupadas) ---
        self.notebook = ttk.Notebook(container)
        self.notebook.pack(fill="both", expand=True)

        # ABA 1: Itens
        tab_itens = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab_itens, text="1. Itens dos XMLs (Marcar Glosas)")

        filtro_bar = ttk.Frame(tab_itens)
        filtro_bar.pack(fill="x", pady=(0, 6))
        ttk.Label(
            filtro_bar,
            text="Duplo clique (ou Espaço) para marcar os itens | Filtrar por Guia:",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        self.var_filtro_guia = tk.StringVar(value="TODAS AS GUIAS")
        self.combo_filtro_guia = ttk.Combobox(filtro_bar, textvariable=self.var_filtro_guia, state="readonly", width=30)
        self.combo_filtro_guia.pack(side="left", padx=8)
        self.combo_filtro_guia.bind("<<ComboboxSelected>>", lambda _e: self._popular_tabela())

        tree_frame = ttk.Frame(tab_itens, style="Card.TFrame")
        tree_frame.pack(fill="both", expand=True)

        colunas = ("sel", "arquivo", "tipo", "guia", "senha", "data", "tab", "codigo", "descricao", "valor")
        self.tree = ttk.Treeview(tree_frame, columns=colunas, show="headings", selectmode="browse")

        headers = {
            "sel": ("Incluir", 60),
            "arquivo": ("Arquivo", 125),
            "tipo": ("Tipo Guia", 100),
            "guia": ("Nº Guia Prestador", 145),
            "senha": ("Senha", 95),
            "data": ("Data Exec.", 80),
            "tab": ("Tab.", 42),
            "codigo": ("Código", 75),
            "descricao": ("Descrição do Procedimento / Material", 260),
            "valor": ("Valor (R$)", 75),
        }
        for col, (texto, largura) in headers.items():
            self.tree.heading(col, text=texto)
            self.tree.column(col, width=largura, anchor="center" if col in ("sel", "data", "tab", "codigo", "valor") else "w")

        scroll_y = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll_y.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll_y.pack(side="right", fill="y")

        self.tree.bind("<Double-1>", self._alternar_selecao_evento)
        self.tree.bind("<space>", self._alternar_selecao_evento)

        # ABA 2: Guias Agrupadas
        tab_guias = ttk.Frame(self.notebook, padding=8)
        self.notebook.add(tab_guias, text="2. Guias Agrupadas (Mesmo Protocolo = Mesmo XML)")

        topo_guias = ttk.Frame(tab_guias)
        topo_guias.pack(fill="x", pady=(0, 6))
        ttk.Label(
            topo_guias,
            text="Guias marcadas (duplo clique para editar Protocolo, Lote, Glosa ou Justificativa de uma guia específica):",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        ttk.Button(
            topo_guias,
            text="Editar Guia Selecionada...",
            style="Secondary.TButton",
            command=self._editar_guia_selecionada,
        ).pack(side="right")

        tree_g_frame = ttk.Frame(tab_guias, style="Card.TFrame")
        tree_g_frame.pack(fill="both", expand=True)

        cols_g = ("guia", "senha", "qtd_itens", "valor_guia", "lote", "protocolo", "guia_rec", "glosa", "justificativa")
        self.tree_guias = ttk.Treeview(tree_g_frame, columns=cols_g, show="headings", selectmode="browse")

        headers_g = {
            "guia": ("Nº Guia Prestador", 150),
            "senha": ("Senha", 95),
            "qtd_itens": ("Itens", 50),
            "valor_guia": ("Total (R$)", 80),
            "lote": ("Nº Lote", 85),
            "protocolo": ("Nº Protocolo", 105),
            "guia_rec": ("Nº Guia Recurso", 150),
            "glosa": ("Glosa", 60),
            "justificativa": ("Justificativa", 240),
        }
        for col, (texto, largura) in headers_g.items():
            self.tree_guias.heading(col, text=texto)
            self.tree_guias.column(
                col, width=largura, anchor="center" if col in ("qtd_itens", "valor_guia", "lote", "protocolo", "glosa") else "w"
            )

        scroll_gy = ttk.Scrollbar(tree_g_frame, orient="vertical", command=self.tree_guias.yview)
        self.tree_guias.configure(yscrollcommand=scroll_gy.set)
        self.tree_guias.pack(side="left", fill="both", expand=True)
        scroll_gy.pack(side="right", fill="y")

        self.tree_guias.bind("<Double-1>", lambda _e: self._editar_guia_selecionada())

        # --- Rodapé: Ações ---
        footer = ttk.Frame(container)
        footer.pack(fill="x", pady=(10, 0))

        ttk.Button(footer, text="Marcar Visíveis", style="Secondary.TButton", command=self.marcar_todos).pack(side="left", padx=(0, 6))
        ttk.Button(footer, text="Desmarcar Todos", style="Secondary.TButton", command=self.desmarcar_todos).pack(side="left")

        self.lbl_resumo = ttk.Label(footer, text="Nenhum XML carregado.", font=("Segoe UI", 9, "bold"))
        self.lbl_resumo.pack(side="left", padx=16)

        ttk.Button(
            footer,
            text="Gerar Recurso de Glosa e Salvar XML...",
            style="Primary.TButton",
            command=self.gerar_e_salvar,
        ).pack(side="right")

    def _detectar_zip_schema_local(self):
        cfg = carregar_config()
        caminho_salvo = cfg.get("xsd_path", "").strip()
        if caminho_salvo and os.path.exists(caminho_salvo):
            self.var_xsd_path.set(caminho_salvo)
            return

        for base in [obter_diretorio_app(), os.getcwd()]:
            padrao_zip = os.path.join(base, "arquivos_schemas_ans_tiss.zip")
            if os.path.exists(padrao_zip):
                self.var_xsd_path.set(padrao_zip)
                salvar_config({"xsd_path": padrao_zip})
                return

    def _persistir_caminho_xsd(self):
        caminho = self.var_xsd_path.get().strip()
        if caminho and os.path.exists(caminho):
            salvar_config({"xsd_path": caminho})

    def selecionar_xml(self):
        caminhos = filedialog.askopenfilenames(
            title="Selecione 1 ou mais XMLs originais (SP-SADT ou Resumo de Internação)",
            filetypes=[("Arquivos XML TISS", "*.xml"), ("Todos os arquivos", "*.*")],
        )
        if not caminhos:
            return

        try:
            todos_itens = []
            primeiro_dados = None
            for caminho in caminhos:
                dados = ler_xml_tiss(caminho)
                if primeiro_dados is None:
                    primeiro_dados = dados
                todos_itens.extend(dados["itens"])

            primeiro_dados["itens"] = todos_itens
            self.dados_origem = primeiro_dados
            self.var_xml_path.set(caminhos[0] if len(caminhos) == 1 else f"{len(caminhos)} arquivos XML carregados")
            self.selecionados.clear()
            self.configs_guias.clear()

            # Preenche lote original como sugestão editável
            self.var_lote.set(self.dados_origem["lote_original"])

            primeira_guia = self.dados_origem["itens"][0]["numero_guia_prestador"]
            if len(primeira_guia) >= 2:
                self.var_guia_recurso.set(primeira_guia[:-2] + "99")
            else:
                self.var_guia_recurso.set(f"{primeira_guia}01")

            guias_unicas = []
            for item in self.dados_origem["itens"]:
                g = item["numero_guia_prestador"]
                if g not in self.configs_guias:
                    guias_unicas.append(g)
                    guia_rec_sug = (g[:-2] + "99") if len(g) >= 2 else f"{g}01"
                    self.configs_guias[g] = {
                        "lote": item["lote_original"],
                        "protocolo": self.var_protocolo.get().strip(),
                        "guia_recurso": guia_rec_sug,
                        "cod_glosa": self.var_cod_glosa.get().strip(),
                        "justificativa": self.var_justificativa.get().strip(),
                        "senha": item["senha"],
                    }

            self.combo_filtro_guia["values"] = ["TODAS AS GUIAS"] + guias_unicas
            self.var_filtro_guia.set("TODAS AS GUIAS")

            self._popular_tabela()
            self._atualizar_tabela_guias()
        except Exception as e:
            messagebox.showerror("Erro ao ler XML", f"Não foi possível processar o arquivo:\n{e}")

    def selecionar_xsd(self):
        caminho = filedialog.askopenfilename(
            title="Selecione o arquivo ZIP de Schemas da ANS",
            filetypes=[("Arquivo ZIP ANS", "*.zip"), ("Todos os arquivos", "*.*")],
        )
        if caminho:
            self.var_xsd_path.set(caminho)
            salvar_config({"xsd_path": caminho})

    def aplicar_em_lote_nas_guias(self):
        if not self.configs_guias:
            messagebox.showwarning("Atenção", "Carregue primeiro pelo menos um arquivo XML.")
            return

        lote = self.var_lote.get().strip()
        prot = self.var_protocolo.get().strip()
        glosa = self.var_cod_glosa.get().strip()
        just = self.var_justificativa.get().strip()

        for g, cfg in self.configs_guias.items():
            if lote:
                cfg["lote"] = lote
            if prot:
                cfg["protocolo"] = prot
            if glosa:
                cfg["cod_glosa"] = glosa
            if just:
                cfg["justificativa"] = just

        self._atualizar_tabela_guias()
        self._atualizar_resumo()
        messagebox.showinfo("Aplicado", "Parâmetros aplicados a todas as guias carregadas.")

    def _popular_tabela(self):
        for row in self.tree.get_children():
            self.tree.delete(row)

        if not self.dados_origem:
            return

        filtro = self.var_filtro_guia.get()
        for idx, item in enumerate(self.dados_origem["itens"]):
            if filtro != "TODAS AS GUIAS" and item["numero_guia_prestador"] != filtro:
                continue
            marca = "[ X ]" if idx in self.selecionados else "[   ]"
            self.tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    marca,
                    item["arquivo_origem"],
                    item["tipo_guia"],
                    item["numero_guia_prestador"],
                    item["senha"],
                    item["data_execucao"],
                    item["codigo_tabela"],
                    item["codigo_item"],
                    item["descricao"],
                    f"{float(item['valor_total']):.2f}",
                ),
            )
        self._atualizar_resumo()

    def _alternar_selecao_evento(self, _event):
        item_id = self.tree.focus()
        if not item_id:
            return
        idx = int(item_id)
        if idx in self.selecionados:
            self.selecionados.remove(idx)
            marca = "[   ]"
        else:
            self.selecionados.add(idx)
            marca = "[ X ]"

        valores = list(self.tree.item(item_id, "values"))
        valores[0] = marca
        self.tree.item(item_id, values=valores)
        self._atualizar_tabela_guias()
        self._atualizar_resumo()

    def marcar_todos(self):
        if not self.dados_origem:
            return
        for item_id in self.tree.get_children():
            idx = int(item_id)
            self.selecionados.add(idx)
            valores = list(self.tree.item(item_id, "values"))
            valores[0] = "[ X ]"
            self.tree.item(item_id, values=valores)
        self._atualizar_tabela_guias()
        self._atualizar_resumo()

    def desmarcar_todos(self):
        if not self.dados_origem:
            return
        self.selecionados.clear()
        for item_id in self.tree.get_children():
            valores = list(self.tree.item(item_id, "values"))
            valores[0] = "[   ]"
            self.tree.item(item_id, values=valores)
        self._atualizar_tabela_guias()
        self._atualizar_resumo()

    def _atualizar_tabela_guias(self):
        for row in self.tree_guias.get_children():
            self.tree_guias.delete(row)

        if not self.dados_origem:
            return

        resumo_por_guia = {}
        for idx in sorted(self.selecionados):
            item = self.dados_origem["itens"][idx]
            g = item["numero_guia_prestador"]
            resumo_por_guia.setdefault(g, {"qtd": 0, "valor": 0.0})
            resumo_por_guia[g]["qtd"] += 1
            resumo_por_guia[g]["valor"] += float(item["valor_total"])

        for g, info in resumo_por_guia.items():
            cfg = self.configs_guias[g]
            self.tree_guias.insert(
                "",
                "end",
                iid=g,
                values=(
                    g,
                    cfg.get("senha", ""),
                    info["qtd"],
                    f"{info['valor']:.2f}",
                    cfg.get("lote", ""),
                    cfg.get("protocolo", ""),
                    cfg.get("guia_recurso", ""),
                    cfg.get("cod_glosa", ""),
                    cfg.get("justificativa", ""),
                ),
            )

    def _editar_guia_selecionada(self):
        guia_num = self.tree_guias.focus()
        if not guia_num:
            messagebox.showinfo("Selecione uma Guia", "Clique em uma guia na tabela para editar seus parâmetros.")
            return

        def on_save(novos_dados: dict):
            self.configs_guias[guia_num].update(novos_dados)
            self._atualizar_tabela_guias()
            self._atualizar_resumo()

        ModalEditarGuia(self, guia_num, self.configs_guias[guia_num], on_save)

    def _atualizar_resumo(self):
        if not self.dados_origem:
            self.lbl_resumo.config(text="Nenhum XML carregado.")
            return
        guias_ativas = {self.dados_origem["itens"][i]["numero_guia_prestador"] for i in self.selecionados}
        total = sum(float(self.dados_origem["itens"][i]["valor_total"]) for i in self.selecionados)
        self.lbl_resumo.config(
            text=f"Lote Origem: {self.dados_origem['lote_original']} | TISS {self.dados_origem['versao_padrao']} | "
            f"Guias: {len(guias_ativas)} | Selecionados: {len(self.selecionados)} item(ns) | Total: R$ {total:.2f}"
        )

    def gerar_e_salvar(self):
        if not self.dados_origem:
            messagebox.showwarning("Atenção", "Selecione primeiro o arquivo XML original.")
            return
        if not self.selecionados:
            messagebox.showwarning("Atenção", "Marque pelo menos 1 item na tabela para gerar o recurso.")
            return

        self._persistir_caminho_xsd()

        for idx in self.selecionados:
            g = self.dados_origem["itens"][idx]["numero_guia_prestador"]
            cfg = self.configs_guias[g]
            if not cfg.get("protocolo") and self.var_protocolo.get().strip():
                cfg["protocolo"] = self.var_protocolo.get().strip()
            if not cfg.get("lote") and self.var_lote.get().strip():
                cfg["lote"] = self.var_lote.get().strip()

        self._atualizar_tabela_guias()

        grupos_protocolo: dict[tuple[str, str], list[dict]] = {}
        for idx in sorted(self.selecionados):
            item = self.dados_origem["itens"][idx]
            g = item["numero_guia_prestador"]
            cfg = self.configs_guias[g]
            lote = cfg.get("lote", "").strip()
            prot = cfg.get("protocolo", "").strip()

            if not lote:
                messagebox.showwarning("Lote Obrigatório", f"Informe o Número do Lote para a guia {g}.")
                return
            if not prot:
                messagebox.showwarning(
                    "Protocolo Obrigatório",
                    f"Informe o Número do Protocolo gerado pela operadora (FacPlan/IPASGO) para a guia {g}.",
                )
                return

            grupos_protocolo.setdefault((lote, prot), []).append(item)

        try:
            seq_base = int(self.var_sequencial.get().strip() or "1")
        except ValueError:
            messagebox.showwarning("Sequencial Inválido", "O Sequencial Transação deve ser numérico.")
            return

        arquivos_gerados = []
        try:
            for offset, ((lote, prot), itens_grupo) in enumerate(grupos_protocolo.items()):
                seq_atual = str(seq_base + offset)
                primeira_guia = itens_grupo[0]["numero_guia_prestador"]
                guia_rec = (
                    self.var_guia_recurso.get().strip()
                    if len(grupos_protocolo) == 1 and self.var_guia_recurso.get().strip()
                    else (self.configs_guias[primeira_guia].get("guia_recurso") or (primeira_guia[:-2] + "99"))
                )

                xml_bytes, hash_md5, status_xsd = construir_xml_recurso(
                    dados_origem=self.dados_origem,
                    itens_selecionados=itens_grupo,
                    configs_guias=self.configs_guias,
                    numero_lote=lote,
                    numero_protocolo=prot,
                    sequencial_transacao=seq_atual,
                    numero_guia_recurso=guia_rec,
                    nome_operadora=self.var_operadora.get(),
                    codigo_glosa_padrao=self.var_cod_glosa.get(),
                    justificativa_padrao=self.var_justificativa.get(),
                    xsd_path=self.var_xsd_path.get(),
                )
                nome_sugerido = f"RECURSO_GLOSA_LOTE_{lote}_PROT_{prot}.xml"
                arquivos_gerados.append((nome_sugerido, lote, prot, xml_bytes, hash_md5, status_xsd))
        except Exception as e:
            messagebox.showerror("Erro de Validação / Geração", f"Falha ao gerar ou validar o XML:\n{e}")
            return

        if len(arquivos_gerados) == 1:
            nome_sugerido, lote_salvar, prot_salvar, xml_bytes, hash_md5, status_xsd = arquivos_gerados[0]
            caminho_salvar = filedialog.asksaveasfilename(
                title="Salvar XML de Recurso de Glosa",
                defaultextension=".xml",
                initialfile=nome_sugerido,
                filetypes=[("Arquivo XML TISS", "*.xml")],
            )
            if not caminho_salvar:
                return

            with open(caminho_salvar, "wb") as f:
                f.write(xml_bytes)

            qtd_guias = len({self.dados_origem["itens"][i]["numero_guia_prestador"] for i in self.selecionados})
            messagebox.showinfo(
                "Recurso de Glosa Gerado",
                f"Arquivo salvo com sucesso ({qtd_guias} guia(s) no mesmo protocolo)!\n\n"
                f"Local: {caminho_salvar}\n"
                f"Lote: {lote_salvar} | Protocolo: {prot_salvar}\n"
                f"Hash MD5 TISS: {hash_md5}\n"
                f"Status XSD: {status_xsd}",
            )
        else:
            pasta_destino = filedialog.askdirectory(
                title=f"Selecione a pasta para salvar os {len(arquivos_gerados)} arquivos XML gerados"
            )
            if not pasta_destino:
                return

            linhas = []
            for nome_sugerido, lote_salvar, prot_salvar, xml_bytes, hash_md5, status_xsd in arquivos_gerados:
                caminho_full = os.path.join(pasta_destino, nome_sugerido)
                with open(caminho_full, "wb") as f:
                    f.write(xml_bytes)
                linhas.append(f"• {nome_sugerido} | MD5: {hash_md5}")

            messagebox.showinfo(
                "Recursos de Glosa Gerados",
                f"{len(arquivos_gerados)} arquivos salvos em:\n{pasta_destino}\n\n" + "\n".join(linhas),
            )


if __name__ == "__main__":
    app = AppRecursoGlosaTISS()
    app.mainloop()