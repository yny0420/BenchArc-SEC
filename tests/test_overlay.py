"""Shared axes and overlay editing, including exports made before the preview timer fires."""

import os
import xml.etree.ElementTree as ET
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from bencharc_sec.core import OverlayCurve, TraceData, fit_overlay, read_trace, render_overlay_svg, suggest_settings


def sample(x, y, label, color):
    trace = TraceData(np.array(x, dtype=float), np.array(y, dtype=float), "ml", "mAU", "raw-data")
    return OverlayCurve(trace, label, color)


def test_volume_column_beats_uv_channel_prefix(tmp_path):
    path = tmp_path / "A.csv"
    path.write_text("Volume (ml),UV 280 (mAU)\n6,1\n7,10\n8,2\n")
    trace = read_trace(path)
    np.testing.assert_equal(trace.x, [6, 7, 8])
    np.testing.assert_equal(trace.y, [1, 10, 2])


def test_shared_axes_and_independent_normalization():
    a = sample([1, 2, 3], [-1, 4, 0], "A & <B> -- 1", "#0072B2")
    b = sample([1.5, 2, 2.5, 5], [1, 12, 3, 0], "样品", "#D55E00")
    curves = [a, b]
    settings = fit_overlay(curves, suggest_settings(a.trace))
    assert (settings.x_min, settings.x_max) == (1, 5)
    assert settings.y_min <= -1 and settings.y_max >= 12
    for normalized in [False, True]:
        settings = fit_overlay(curves, replace(settings, normalize=normalized))
        svg = render_overlay_svg(curves, settings)
        root = ET.fromstring(svg)
        lines = root.findall("{*}g/{*}polyline")
        assert [line.get("stroke") for line in lines] == [a.color, b.color]
        points = [line.get("points").split() for line in lines]
        assert [len(p) for p in points] == [3, 4]
        ax, ay = map(float, points[0][1].split(","))
        bx, by = map(float, points[1][1].split(","))
        assert ax == bx
        assert (ay == by) if normalized else (ay > by)
        assert svg.count("normalized to visible maximum") == (2 if normalized else 0)
        assert [t.text for t in root.findall("{*}text")][:2] == [a.label, b.label]
    np.testing.assert_equal(a.trace.y, [-1, 4, 0])
    np.testing.assert_equal(b.trace.y, [1, 12, 3, 0])


def test_overlay_clips_without_connecting_peaks_and_preserves_long_traces():
    x = np.linspace(0, 4, 5000)
    a = sample(x, 1 + np.sin(x), "A", "#112233")
    b = sample([0, 1, 2, 3, 4], [0, 10, 1, 10, 0], "B", "#334455")
    settings = replace(suggest_settings(a.trace), y_max=3)
    root = ET.fromstring(render_overlay_svg([a, b], settings, legend=False))
    first, second = root.findall("{*}g")
    assert len(first.findall("{*}polyline")) == 3
    assert len(second.findall("{*}polyline")) == 3
    with pytest.raises(ValueError, match="B: No points"):
        render_overlay_svg([a, b], replace(settings, normalize=True, normalization_mode="peak",
                                          normalization_peak_x=0.5, normalization_window=0.1))


def test_overlay_window(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QColorDialog
    from bencharc_sec.app import BenchArcSECWindow

    app = QApplication.instance() or QApplication([])
    window = BenchArcSECWindow()
    files = [tmp_path / name for name in ("A.csv", "B.tsv", "C.csv")]
    for i, path in enumerate(files):
        path.write_text(f"ml,mAU\n6,0\n7,{i+1}\n8,1\n9,0\n".replace(",", "\t" if i == 1 else ","))
    window.add_paths(files[:2])
    window.y_max.setValue(7)
    window.update_preview()
    single = window.current_svg
    window.overlay.click()
    window.add_paths(files[2:])
    assert window.current_svg.count("<polyline") == 3
    window.curve_table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    window.curve_table.item(0, 0).setText("A & B")
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#702135"))
    window.curve_table.cellWidget(0, 1).click()
    window.save_svg(tmp_path / "overlay.svg")
    svg = (tmp_path / "overlay.svg").read_text()
    assert "A &amp; B" in svg and 'stroke="#702135"' in svg and svg.count("<polyline") == 2
    assert window.save_png(tmp_path / "overlay.png")
    with Image.open(tmp_path / "overlay.png") as image:
        assert image.info["dpi"][0] == pytest.approx(600, abs=0.1)
        assert image.convert("RGB").getpixel((162 * 4, 78 * 4)) != (255, 255, 255)
    window.normalization_mode.setCurrentIndex(1)
    window.show_legend.click()
    window.y_max.setValue(1.5)
    window.overlay.click()
    assert window.current_svg == single
    assert window.y_max.value() == 7
    window.overlay.click()
    assert window.y_max.value() == 1.5
    assert window.current_svg.count("normalized to visible maximum") == 2
    assert 'height="600"' in window.current_svg
    for row in range(3):
        window.curve_table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
    with pytest.raises(ValueError):
        window.save_svg(tmp_path / "empty.svg")
    assert not (tmp_path / "empty.svg").exists()
    window.close()
    app.processEvents()
