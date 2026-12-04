import os


def export_slides(path, directory, stop, update):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    app = deck = None
    try:
        app = Dispatch("PowerPoint.Application")
        # Open a hidden copy so closing it cannot close the operator's presentation.
        deck = app.Presentations.Open(str(path.resolve()), -1, -1, 0)
        page = deck.PageSetup
        scale = 1600 / max(page.SlideWidth, page.SlideHeight)
        width, height = round(page.SlideWidth * scale), round(page.SlideHeight * scale)
        for index in range(deck.Slides.Count):
            if stop.is_set():
                break
            destination = directory / f"slide-{index}.png"
            deck.Slides.Item(index + 1).Export(str(destination), "PNG", width, height)
            update(index, str(destination))
    finally:
        try:
            if deck is not None:
                deck.Close()
        finally:
            page = deck = app = None
            pythoncom.CoUninitialize()


def shown_slide(windows, path):
    """Return the slide index in the file, including for a custom slide show."""
    for window in windows:
        if os.path.normcase(window.Presentation.FullName) == path:
            return window.View.Slide.SlideIndex - 1
    return None


def follow(path, stop, update):
    import pythoncom
    from pywintypes import com_error
    from win32com.client import GetActiveObject

    path = os.path.normcase(os.path.abspath(path))
    pythoncom.CoInitialize()
    app = None
    previous = object()
    try:
        while not stop.is_set():
            index = None
            try:
                if app is None:
                    app = GetActiveObject("PowerPoint.Application")
                windows = app.SlideShowWindows
                index = shown_slide((windows.Item(i) for i in range(1, windows.Count + 1)), path)
            except com_error as exc:
                if exc.hresult in (-2147418111, -2147417846):
                    stop.wait(0.25)
                    continue
                app = None
            if not stop.is_set() and index != previous:
                previous = index
                update(index)
            stop.wait(0.25 if app is not None else 0.75)
    finally:
        app = None
        pythoncom.CoUninitialize()
