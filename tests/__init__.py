from mkga.console import ensure_utf8_output

ensure_utf8_output()   # живые тесты печатают «³» и «→»: без этого на Windows в трубу они падают с UnicodeEncodeError
