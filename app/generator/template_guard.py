"""Check shipped templates against the reviewed 2026—2027 release."""
import hashlib
import os
import shutil
import zipfile
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from docxtpl import DocxTemplate

VERSION = "2026—2027 学年版"
VALID_THROUGH = date(2027, 7, 31)
HASHES = {
    "年度档案封皮.docx": "F4E32BD729D4E05DA0F5BB4580A1ED88A8400B6A595E451038A1D3714CBEF3F6",
    "年度工作计划.docx": "7F804A622991713842DC635CAC046A1D7F378A1B8D6AB08D8E9D6A3A9D73E001",
    "年度工作总结.docx": "EA888D0CCBF11C2CCA074D75E05805CA7866C71BD38FFE50A30AB63213D7E4C2",
    "文化导航申报表.docx": "A54A88D62A86CB004095BD2B6002ABDC36F1CBB932535C1E7BAAC1826852933B",
    "月份档案封皮.docx": "F982C2A25BEEB25388F835F08B6AE89331A5684FC894C37432060DA933139881",
    "月份工作计划.docx": "514CE2CA51F38D155C7A60C699A44B74E4C9B28EF6D340685DD1D0BC9052B358",
    "月份工作总结.docx": "6E3CFCC4715986587C51DA992B9950B3525C25007B28D56DAACE30BD2E8E87A2",
}

LEGACY_STANDARD_HASHES = {
    "C0CCC2AE75136C595FA631C0189516AD56703AE7D4633527CBE63278ED90BB02",
    "24AE88DD58DD4AD7BD6A563D98D95CC69E1FC1BA2477FE50443F697AE6AD0CDD",
    "9959DCECDFA08C3612D0AC399D3C8C6835D73FCB1357D3D6F73C6F5783DE27A1",
    "8237A98512D3D98131AB07DD045228231358E49E47D0E88AAA2C1C2E23B41875",
    "7D845BA73AAD0E168F8F0560410B360E298FDB71BAFCAD6AC27FDCDE631FD1A3",
    "D7940914B57425A2DCF9181168220485CCF5B511609FC20D1E86FCCF83AEA9D8",
    "FAACC55C505DB2EC0D4A4901E1D0BF2DC6722625572BD79FE22745E20E0B0C5D",
    "8E8817A7160ECBF97B5935C4AF9AC2D005A46AEBEBCA198A55BD35D352AA15AD",
    "23D3B104D6D5171BE53159F29913FAB3191705B23F813CFBBD4513DF21F4E993",
    "4F1B4FA83AF41370BED1218318F9D7C15A5D3E4C9FE2E051863C76717DB5CC2B",
    "428686B1E00B24BE13A636C30E689F558BA52E21DA9427D0F5C8E58A221E8168",
    "DA70CB72B41481B8E993184E7570719FFF3152D42CFFFA5A944BC12B014F799B",
    "8C9844ECC9045F289879AD728CB5C4EEA5B43ADAC3767D2737BA4718A68AF0BF",
    "9AA84572A46B1B608DF21B349A52327655349F151B0E8F1521B29DDA3A1D15FC",
}
LEGACY_MANIFEST_HASHES = {
    "D782D1ABD126BE3830A48BF95C2094B1538C0D3598B03475289AB27A1BD2F765",
    "FABB1C94BDAB904D524F8D38636732DEE9013B8021E492D384E3B0B39C764D38",
}


def version_is_outdated(today: date | None = None) -> bool:
    return (today or date.today()) > VALID_THROUGH


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def check_template(root: Path, path: Path) -> None:
    if not path.exists():
        raise ValueError(f"未找到模板“{path.name}”。标准模板可点击“恢复标准模板”。")
    if path.parent.resolve() == (root / "templates").resolve() and path.name in HASHES:
        if file_hash(path) != HASHES[path.name]:
            raise ValueError(f"标准模板“{path.name}”与{VERSION}不一致，请点击“恢复标准模板”。自定义样式请放入根目录“模板.docx”。")
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() is not None or "word/document.xml" not in archive.namelist():
                raise ValueError("压缩结构损坏")
            for name in archive.namelist():
                if name.startswith("word/") and name.endswith(".xml"):
                    data = archive.read(name)
                    if b"txbxContent" in data:
                        for node in ET.fromstring(data).iter():
                            if node.tag.endswith("}txbxContent"):
                                content = "".join(child.text or "" for child in node.iter() if child.tag.endswith("}t"))
                                if "{{" in content or "{%" in content:
                                    raise ValueError("文本框中的占位符暂不支持，请把占位符放到正文、表格或页眉页脚")
        DocxTemplate(path).get_undeclared_template_variables()
    except Exception as exc:
        raise ValueError(f"模板“{path.name}”损坏或占位符格式不正确：{exc}") from exc


def restore_standard_templates(root: Path) -> int:
    source_dir = root / "默认模板"
    target_dir = root / "templates"
    target_dir.mkdir(parents=True, exist_ok=True)
    for name, expected in HASHES.items():
        source = source_dir / name
        if not source.exists() or file_hash(source) != expected:
            raise ValueError(f"恢复资源“{name}”缺失或损坏，请重新解压完整程序包。")
    for name in HASHES:
        source = source_dir / name
        target = target_dir / name
        temporary = target.with_name(target.name + ".restore.tmp")
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    return len(HASHES)
