# Ajuda do ensaio: digita, le a tela e manda Ctrl+C numa janela de console. Entrada pelas variaveis C_*.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class Con {
  [StructLayout(LayoutKind.Sequential)] public struct Coord { public short X; public short Y; }
  [StructLayout(LayoutKind.Sequential)] public struct Rect { public short L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct Info { public Coord Size; public Coord Cursor; public ushort Attr; public Rect Window; public Coord Max; }
  [StructLayout(LayoutKind.Explicit)] public struct Record {
    [FieldOffset(0)] public ushort Kind;
    [FieldOffset(4)] public int KeyDown;
    [FieldOffset(8)] public ushort Repeat;
    [FieldOffset(10)] public ushort VirtualKey;
    [FieldOffset(12)] public ushort ScanCode;
    [FieldOffset(14)] public ushort Ch;
    [FieldOffset(16)] public uint Control;
  }
  [DllImport("kernel32.dll")] static extern bool FreeConsole();
  [DllImport("kernel32.dll", SetLastError = true)] static extern bool AttachConsole(uint pid);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern IntPtr CreateFileW(string n, uint access, uint share, IntPtr sa, uint disp, uint flags, IntPtr t);
  [DllImport("kernel32.dll", SetLastError = true)] static extern bool WriteConsoleInputW(IntPtr h, Record[] r, uint n, out uint written);
  [DllImport("kernel32.dll")] static extern bool GetNumberOfConsoleInputEvents(IntPtr h, out uint n);
  [DllImport("kernel32.dll", SetLastError = true)] static extern bool GetConsoleScreenBufferInfo(IntPtr h, out Info i);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool ReadConsoleOutputCharacterW(IntPtr h, [Out] char[] b, uint n, Coord c, out uint read);
  [DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(IntPtr h, bool add);
  [DllImport("kernel32.dll", SetLastError = true)] static extern bool GenerateConsoleCtrlEvent(uint e, uint group);

  static IntPtr input = IntPtr.Zero, output = IntPtr.Zero;
  static IntPtr Open(string name) {
    IntPtr h = CreateFileW(name, 0xC0000000u, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
    if (h == new IntPtr(-1)) throw new Exception("CreateFile " + name + ": " + Marshal.GetLastWin32Error());
    return h;
  }
  public static void Attach(int pid) {
    FreeConsole();
    if (!AttachConsole((uint)pid)) throw new Exception("AttachConsole: " + Marshal.GetLastWin32Error());
    input = Open("CONIN$");
    output = Open("CONOUT$");
  }
  public static void Send(string text) {
    var list = new List<Record>();
    foreach (char c in text) {
      if (c == '\r') continue;
      ushort ch = c == '\n' ? (ushort)13 : (ushort)c;
      ushort vk = c == '\n' ? (ushort)13 : (ushort)0;
      foreach (int down in new int[] { 1, 0 })
        list.Add(new Record { Kind = 1, KeyDown = down, Repeat = 1, VirtualKey = vk, Ch = ch });
    }
    uint w; var a = list.ToArray();
    if (!WriteConsoleInputW(input, a, (uint)a.Length, out w)) throw new Exception("WriteConsoleInput: " + Marshal.GetLastWin32Error());
  }
  public static uint Pending() { uint n; GetNumberOfConsoleInputEvents(input, out n); return n; }
  public static string Screen(out string cursorLine) {
    Info i;
    if (!GetConsoleScreenBufferInfo(output, out i)) throw new Exception("ScreenBufferInfo: " + Marshal.GetLastWin32Error());
    var all = new StringBuilder();
    var line = new StringBuilder();
    var buf = new char[i.Size.X];
    cursorLine = "";
    for (short y = 0; y <= i.Cursor.Y; y++) {
      uint n;
      ReadConsoleOutputCharacterW(output, buf, (uint)buf.Length, new Coord { X = 0, Y = y }, out n);
      line.Append(buf, 0, (int)n);
      bool wraps = n == buf.Length && buf[n - 1] != ' ';
      if (!wraps || y == i.Cursor.Y) {
        string s = line.ToString().TrimEnd();
        all.Append(s).Append('\n');
        if (y == i.Cursor.Y) cursorLine = s;
        line.Length = 0;
      }
    }
    return all.ToString();
  }
  public static void CtrlC() {
    SetConsoleCtrlHandler(IntPtr.Zero, true);
    if (!GenerateConsoleCtrlEvent(0, 0)) throw new Exception("Ctrl+C: " + Marshal.GetLastWin32Error());
    System.Threading.Thread.Sleep(2000);
  }
}
'@

trap {
  if ($env:C_ERRO) { [IO.File]::WriteAllText($env:C_ERRO, ($_ | Out-String)) }
  exit 3
}

[Con]::Attach([int]$env:C_ALVO)
if ($env:C_ACAO -eq 'digitar') {
  [Con]::Send([IO.File]::ReadAllText($env:C_ARQ))
} elseif ($env:C_ACAO -eq 'ctrlc') {
  [Con]::CtrlC()
} elseif ($env:C_ACAO -eq 'esperar') {
  $fim = (Get-Date).AddSeconds([int]$env:C_SEG)
  $livres = 0
  $res = 'tempo'
  $cursor = ''
  while ($true) {
    $tela = [Con]::Screen([ref]$cursor)
    if ($env:C_PADRAO -and $tela -match $env:C_PADRAO) { $res = 'texto'; break }
    if ($env:C_URL) {
      try { [void](Invoke-WebRequest -UseBasicParsing $env:C_URL -TimeoutSec 3); $res = 'http'; break } catch { }
    }
    if ($env:C_LIVRE) {
      if ($cursor -match '^PS .*>$' -and [Con]::Pending() -le 1) { $livres++ } else { $livres = 0 }
      if ($livres -ge 3) { $res = 'livre'; break }
    }
    if ((Get-Date) -gt $fim) { break }
    Start-Sleep -Seconds 1
  }
  Start-Sleep -Milliseconds 700
  $tela = [Con]::Screen([ref]$cursor)
  [IO.File]::WriteAllText($env:C_ARQ, $tela, (New-Object Text.UTF8Encoding($false)))
  [IO.File]::WriteAllText("$($env:C_ARQ).res", $res)
}
exit 0
