"""Utilitarios compartilhados de encoding/mojibake dos extratores.

- corrigir_mojibake: desfaz double-encoding UTF-8 lido como cp1252/latin1.
- decodificar_bytes: decodifica o export do Tasy tentando UTF-8 e caindo
  para cp1252 (Windows-1252), sem corromper acentos.
"""

from typing import Any

# Marcadores de double-encoding UTF-8 lido como cp1252/latin1.
# Inclui "â", que cobre travessoes, aspas e € (ex: 'â€“' -> '-').
MARCAS_MOJIBAKE = ("Ã", "Â", "â")


def _tem_marca_mojibake(texto: str) -> bool:
    return any(marca in texto for marca in MARCAS_MOJIBAKE)


def corrigir_mojibake(valor: Any) -> Any:
    """Corrige texto com double-encoding tipo 'GoiÃ¢nia' -> 'Goiânia'.

    Retorna o valor inalterado se nao for str ou se nao houver marca de mojibake.
    """
    if not isinstance(valor, str):
        return valor
    if not _tem_marca_mojibake(valor):
        return valor
    texto = valor
    # ate 2 niveis (cobre double-encoding)
    for _ in range(2):
        if not _tem_marca_mojibake(texto):
            break
        corrigido = None
        for enc in ("cp1252", "latin1"):
            try:
                corrigido = texto.encode(enc).decode("utf-8")
                break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        if corrigido is None or corrigido == texto:
            break
        texto = corrigido
    return texto


def decodificar_bytes(conteudo: bytes) -> str:
    """Decodifica texto exportado pelo Tasy (TSV) preservando acentos.

    Tenta UTF-8 (inclusive com BOM) primeiro; se o conteudo nao for UTF-8
    valido, assume Windows-1252, que e o encoding atual do export. O fallback
    usa errors="replace" para nao abortar a extracao por um byte invalido
    isolado (ex.: 0x81, indefinido no cp1252).
    """
    if conteudo.startswith(b"\xef\xbb\xbf"):
        try:
            return conteudo.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    try:
        return conteudo.decode("utf-8")
    except UnicodeDecodeError:
        return conteudo.decode("cp1252", errors="replace")
