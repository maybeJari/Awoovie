import ctypes
import os
import threading

# from the windows headers
WM_DESTROY, WM_CLOSE, WM_NULL, WM_TIMER = 0x0002, 0x0010, 0x0000, 0x0113
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
CLICKED, BALLOON = 0x8001, 0x8002  # our own messages
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 16
MF_STRING, MF_GRAYED, MF_CHECKED, MF_SEPARATOR = 0, 1, 8, 0x800

LRESULT = ctypes.c_ssize_t
HANDLE = ctypes.c_void_p


class IconData(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("hWnd", HANDLE),
        ("uID", ctypes.c_uint32),
        ("uFlags", ctypes.c_uint32),
        ("uCallbackMessage", ctypes.c_uint32),
        ("hIcon", HANDLE),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", ctypes.c_uint32),
        ("dwStateMask", ctypes.c_uint32),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", ctypes.c_uint32),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", ctypes.c_uint32),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", HANDLE),
    ]


class Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class Message(ctypes.Structure):
    _fields_ = [
        ("hwnd", HANDLE),
        ("message", ctypes.c_uint32),
        ("wParam", ctypes.c_size_t),
        ("lParam", LRESULT),
        ("time", ctypes.c_uint32),
        ("pt", Point),
    ]


def load_windows():
    user32, shell32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32")
    uint, text = ctypes.c_uint32, ctypes.c_wchar_p
    number, word = ctypes.c_int, ctypes.c_size_t
    # without these, 64-bit handles get cut in half
    for function, result, arguments in (
        (user32.CreateWindowExW, HANDLE, [uint, text, text, uint, *[number] * 4, *[HANDLE] * 4]),
        (user32.DefWindowProcW, LRESULT, [HANDLE, uint, word, LRESULT]),
        (user32.DestroyWindow, number, [HANDLE]),
        (user32.DispatchMessageW, LRESULT, [HANDLE]),
        (user32.GetCursorPos, number, [HANDLE]),
        (user32.GetMessageW, number, [HANDLE, HANDLE, uint, uint]),
        (user32.LoadImageW, HANDLE, [HANDLE, text, uint, number, number, uint]),
        (user32.PostMessageW, number, [HANDLE, uint, word, LRESULT]),
        (user32.PostQuitMessage, None, [number]),
        (user32.RegisterClassW, ctypes.c_uint16, [HANDLE]),
        (user32.RegisterWindowMessageW, uint, [text]),
        (user32.SetForegroundWindow, number, [HANDLE]),
        (user32.SetTimer, word, [HANDLE, word, uint, HANDLE]),
        (user32.KillTimer, number, [HANDLE, word]),
        (user32.CreatePopupMenu, HANDLE, []),
        (user32.AppendMenuW, number, [HANDLE, uint, word, text]),
        (user32.TrackPopupMenu, number, [HANDLE, uint, number, number, number, HANDLE, HANDLE]),
        (user32.DestroyMenu, number, [HANDLE]),
        (user32.GetSystemMetrics, number, [number]),
        (shell32.Shell_NotifyIconW, number, [uint, HANDLE]),
    ):
        function.restype, function.argtypes = result, arguments
    return user32, shell32


class Tray:
    # the icon next to the clock. menu() returns (text, action, state) rows, a text of "" is a line
    def __init__(self, name, icon, opened, menu, log):
        self.name, self.icon, self.opened, self.menu, self.log = name, str(icon), opened, menu, log
        self.window, self.added, self.balloon = None, False, ("", "")
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        if os.name == "nt":
            self.thread.start()

    def stop(self):
        # an icon that isn't taken away stays there until the mouse touches it
        if self.window and self.thread.is_alive():
            self.user32.PostMessageW(self.window, WM_CLOSE, 0, 0)
            self.thread.join(3)

    def tell(self, title, text):
        self.balloon = (title, text)
        if self.window:
            self.user32.PostMessageW(self.window, BALLOON, 0, 0)

    def _run(self):
        try:
            self._make_window()
            message = Message()
            while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                self.user32.DispatchMessageW(ctypes.byref(message))
        except Exception as error:
            self.log("Could not show the tray icon", "warning", error)

    def _make_window(self):
        # windows sends the clicks to a window, this one is never shown
        self.user32, self.shell32 = load_windows()
        handler = ctypes.WINFUNCTYPE(LRESULT, HANDLE, ctypes.c_uint32, ctypes.c_size_t, LRESULT)

        class WindowClass(ctypes.Structure):
            _fields_ = [
                ("style", ctypes.c_uint32),
                ("lpfnWndProc", handler),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", HANDLE),
                ("hIcon", HANDLE),
                ("hCursor", HANDLE),
                ("hbrBackground", HANDLE),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p),
            ]

        self.handler = handler(self._message)  # has to live as long as the window
        kind = WindowClass(lpfnWndProc=self.handler, lpszClassName="MediaServerTray")
        self.user32.RegisterClassW(ctypes.byref(kind))
        self.restarted = self.user32.RegisterWindowMessageW("TaskbarCreated")
        size = self.user32.GetSystemMetrics(49), self.user32.GetSystemMetrics(50)  # small icon
        self.picture = self.user32.LoadImageW(None, self.icon, 1, *size, 0x10)
        self.window = self.user32.CreateWindowExW(
            0, "MediaServerTray", self.name, 0, 0, 0, 0, 0, None, None, None, None
        )
        if not self.window:
            raise OSError("Windows did not make the window for it")
        self._add()
        self.ready.set()

    def _icon(self, action, flags, **values):
        data = IconData(cbSize=ctypes.sizeof(IconData), hWnd=self.window, uID=1, uFlags=flags, **values)
        return bool(self.shell32.Shell_NotifyIconW(action, ctypes.byref(data)))

    def _add(self):
        flags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self.added = self._icon(
            NIM_ADD, flags, uCallbackMessage=CLICKED, hIcon=self.picture, szTip=self.name[:127]
        )
        if not self.added:
            # right after signing in to windows the taskbar may not be there yet
            self.user32.SetTimer(self.window, 1, 2000, None)

    def _message(self, window, message, word, value):
        try:
            if message == CLICKED and value == WM_LBUTTONUP:
                self._do(self.opened)
            elif message == CLICKED and value == WM_RBUTTONUP:
                self._show_menu(window)
            elif message == BALLOON:
                title, text = self.balloon
                self._icon(NIM_MODIFY, NIF_INFO, szInfoTitle=title[:63], szInfo=text[:255], dwInfoFlags=1)
            elif message == WM_TIMER:
                self.user32.KillTimer(window, 1)
                if not self.added:
                    self._add()
            elif message == self.restarted:
                self._add()  # explorer started again and forgot every icon
            elif message == WM_CLOSE:
                self.user32.DestroyWindow(window)
            elif message == WM_DESTROY:
                self._icon(NIM_DELETE, 0)
                self.user32.PostQuitMessage(0)
            else:
                return self.user32.DefWindowProcW(window, message, word, value)
        except Exception as error:
            self.log("The tray icon had a problem", "warning", error, simple=False)
        return 0

    def _show_menu(self, window):
        rows, menu, place = self.menu(), self.user32.CreatePopupMenu(), Point()
        for number, (text, _, state) in enumerate(rows, 1):
            if text:
                self.user32.AppendMenuW(menu, MF_STRING | state, number, text)
            else:
                self.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        self.user32.GetCursorPos(ctypes.byref(place))
        self.user32.SetForegroundWindow(window)  # or the menu stays open when clicking elsewhere
        picked = self.user32.TrackPopupMenu(menu, 0x0182, place.x, place.y, 0, window, None)
        self.user32.PostMessageW(window, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        if picked:
            self._do(rows[picked - 1][1])

    def _do(self, action):
        # starting the server takes a while, the icon has to keep answering
        threading.Thread(target=self._safely, args=(action,), daemon=True).start()

    def _safely(self, action):
        try:
            action()
        except Exception as error:
            self.log(str(error), "error", "From the tray icon")
