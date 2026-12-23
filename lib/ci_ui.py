# -*- coding: utf-8 -*-
"""CI Tools windows: one look for every button (mockup v1, 2026-12-18).

    import ci_ui
    ui = ci_ui.UI("Swap Valve", build=BUILD)          # dev=True for Dev tools (orange)
    ui.message("4 valves swapped\nAll connected.", kind="ok")      # OK box; returns the button clicked
    ui.stop("Select fabrication pipes first.")                    # OK box, then the script ends
    ui.choice("2 of 7 aren't visible", [("Zoom to the 5 visible", "Stay in this view"), ...])
    ui.pick("Pick the weld end", items, hint=lambda x: ...)        # searchable list, returns the item
    ui.ask_text("Name this snapshot", default="before")
    ui.form("What do you want to number?", fields, change)         # drop-downs and text boxes with a live preview
    ui.toast("Swapped", "Nibco T-585-70", kind="ok")              # bottom right of Revit, closes itself
    bar = ui.click_bar("Click a valve"); bar.update(3, "Nibco T-585"); bar.close()
    ui.check_list("2 items to check", rows, report=path)          # stays open; row click = select + zoom

Every call falls back to the plain pyRevit window (forms.alert, SelectFromList, ...) if ours can't open,
so a tool never breaks because of its window. ui.errors keeps why (UI Preview shows it).
WPF and Revit are loaded only when a window opens (_wpf, _revit), so tests can drive this module with
stand-ins (checks/sim/test_ui.py). Scripts that show a toast, the click bar or a check list set
__persistentengine__ = True, as pyRevit asks for modeless windows and event handlers."""
import sys

import ci_ui_text as ut

_W = []           # the loaded WPF namespace (one item), see _wpf()
_live = {}        # windows that outlive the script: toast, bars, check lists (kept from garbage collection)


class _Wpf(object):
    """The .NET names the windows use, loaded once."""
    def __init__(self):
        import clr
        for a in ("PresentationFramework", "PresentationCore", "WindowsBase", "System.Xaml"):
            clr.AddReference(a)
        import System
        import System.Windows as win
        import System.Windows.Controls as ctl
        import System.Windows.Media as media
        import System.Windows.Media.Animation as anim
        import System.Windows.Interop as interop
        import System.Windows.Threading as threading
        import System.Windows.Input as inp
        import System.Windows.Markup as markup
        import System.Diagnostics as diag
        self.System, self.win, self.ctl, self.media, self.anim = System, win, ctl, media, anim
        self.interop, self.threading, self.inp, self.markup, self.diag = interop, threading, inp, markup, diag
        self._conv = media.BrushConverter()

    def brush(self, hex_color):
        return self._conv.ConvertFromString(hex_color)

    def load(self, xaml):
        return self.markup.XamlReader.Parse(xaml)

    def send_esc(self, hwnd=None):
        """Brings Revit's own window (hwnd) to the front and presses Esc there, as if you clicked Revit and
        pressed Esc: that ends a PickObject. (22.6 activated the process's first window, which could be our
        bar, so the Esc never reached Revit.) Returns how the key was sent."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            if hwnd is not None:
                user32.SetForegroundWindow(ctypes.c_void_p(int(hwnd.ToInt64())))
            user32.keybd_event(0x1B, 0, 0, 0)          # Esc down
            user32.keybd_event(0x1B, 0, 2, 0)          # Esc up
            return "keybd"
        except Exception:
            pass
        import clr
        clr.AddReference("System.Windows.Forms")
        from System.Windows.Forms import SendKeys
        SendKeys.SendWait("{ESC}")
        return "sendkeys"

    def open_path(self, path):
        psi = self.diag.ProcessStartInfo(path)
        psi.UseShellExecute = True          # needed on Revit 2025+ (.NET 8) to open a file or folder
        self.diag.Process.Start(psi)


def _wpf():
    if not _W:
        _W.append(_Wpf())
    return _W[0]


def _revit():
    """pyRevit's host app (uiapp, uidoc), or None outside Revit."""
    try:
        from pyrevit import HOST_APP
        return HOST_APP
    except Exception:
        return None


def _forms():
    from pyrevit import forms
    return forms


# ---- Window layouts ---------------------------------------------------------------------------
# One frame for message, choice, list pick and text input: the parts a call doesn't use stay hidden.
FRAME_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        xmlns:sh="clr-namespace:System.Windows.Shell;assembly=PresentationFramework"
        Title="CI Tools" Width="540" SizeToContent="Height" WindowStyle="None" ResizeMode="NoResize"
        Background="White" Foreground="#1D2330" FontFamily="Segoe UI" FontSize="15"
        BorderBrush="#C9CED6" BorderThickness="1" ShowInTaskbar="False" WindowStartupLocation="CenterOwner">
  <sh:WindowChrome.WindowChrome>
    <sh:WindowChrome CaptionHeight="42" GlassFrameThickness="0" ResizeBorderThickness="0" CornerRadius="0"
                     UseAeroCaptionButtons="False"/>
  </sh:WindowChrome.WindowChrome>
  <Window.Resources>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="MinWidth" Value="96"/>
      <Setter Property="Height" Value="38"/>
      <Setter Property="Margin" Value="10,0,0,0"/>
      <Setter Property="Padding" Value="18,0"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="Foreground" Value="#1D2330"/>
      <Setter Property="BorderBrush" Value="#CFD4DB"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" CornerRadius="7" BorderThickness="1" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Cmd" TargetType="Button">
      <Setter Property="Margin" Value="0,8,0,0"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="BorderBrush" Value="#E4E7EC"/>
      <Setter Property="HorizontalContentAlignment" Value="Left"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" CornerRadius="8" BorderThickness="1" Padding="14,9"
                    Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}">
              <ContentPresenter HorizontalAlignment="Left"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#1F74C8"/>
              </Trigger>
              <Trigger Property="IsKeyboardFocused" Value="True">
                <Setter TargetName="bd" Property="BorderBrush" Value="#1F74C8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Close" TargetType="Button">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="Transparent" Width="42" Height="42">
              <TextBlock Text="&#x2715;" FontSize="13" Foreground="#8A93A0" HorizontalAlignment="Center"
                         VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EEF1F5"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Row" TargetType="ListBoxItem">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="ListBoxItem">
            <Border x:Name="rb" Background="Transparent" BorderBrush="Transparent" BorderThickness="4,0,0,0"
                    Padding="14,7">
              <ContentPresenter/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="rb" Property="Background" Value="#F5F6F8"/>
              </Trigger>
              <Trigger Property="IsSelected" Value="True">
                <Setter TargetName="rb" Property="Background" Value="#EEF5FC"/>
                <Setter TargetName="rb" Property="BorderBrush" Value="#1F74C8"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Height="42" BorderBrush="#E4E7EC" BorderThickness="0,0,0,1">
      <DockPanel>
        <Button x:Name="b_close" DockPanel.Dock="Right" Style="{StaticResource Close}"
                sh:WindowChrome.IsHitTestVisibleInChrome="True" IsTabStop="False"/>
        <Border x:Name="badge" Background="#D93A2B" CornerRadius="4" Padding="5,1" Margin="14,0,8,0"
                VerticalAlignment="Center">
          <TextBlock Text="CI" Foreground="White" FontWeight="Bold" FontSize="11"/>
        </Border>
        <TextBlock x:Name="title_text" FontSize="14" VerticalAlignment="Center" Text="CI Tools"/>
      </DockPanel>
    </Border>
    <DockPanel DockPanel.Dock="Bottom" Margin="24,14,22,18" LastChildFill="False">
      <TextBlock x:Name="build_text" DockPanel.Dock="Left" FontSize="12" Foreground="#9AA3B0"
                 VerticalAlignment="Center"/>
      <StackPanel x:Name="buttons" DockPanel.Dock="Right" Orientation="Horizontal"/>
    </DockPanel>
    <Grid Margin="24,20,24,4">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <Border x:Name="icon" Grid.Column="0" Width="36" Height="36" CornerRadius="18" Background="#1F74C8"
              VerticalAlignment="Top" Margin="0,0,14,0">
        <TextBlock x:Name="icon_text" Text="i" Foreground="White" FontWeight="Bold" FontSize="18"
                   HorizontalAlignment="Center" VerticalAlignment="Center"/>
      </Border>
      <StackPanel Grid.Column="1">
        <TextBlock x:Name="head" FontSize="19" FontWeight="Bold" TextWrapping="Wrap" Margin="0,4,0,0"/>
        <TextBlock x:Name="body" Foreground="#333B48" TextWrapping="Wrap" Margin="0,6,0,0" LineHeight="21"/>
        <StackPanel x:Name="choices" Visibility="Collapsed" Margin="0,6,0,0"/>
        <Grid x:Name="search_box" Visibility="Collapsed" Margin="0,12,0,8">
          <TextBox x:Name="search" Height="38" Padding="28,0,8,0" VerticalContentAlignment="Center" BorderBrush="#1F74C8" BorderThickness="2"/>
          <TextBlock Text="&#x2315;" Foreground="#9AA3B0" Margin="11,0,0,0" VerticalAlignment="Center"
                     IsHitTestVisible="False"/>
          <TextBlock x:Name="search_hint" Text="Search..." Foreground="#9AA3B0" Margin="32,0,0,0"
                     VerticalAlignment="Center" IsHitTestVisible="False"/>
        </Grid>
        <ListBox x:Name="items" Visibility="Collapsed" MaxHeight="380" BorderBrush="#E4E7EC"
                 ItemContainerStyle="{StaticResource Row}" ScrollViewer.HorizontalScrollBarVisibility="Disabled"/>
        <TextBlock x:Name="count_text" Visibility="Collapsed" FontSize="12" Foreground="#6B7585"
                   Margin="0,6,0,0"/>
        <TextBox x:Name="text_box" Visibility="Collapsed" Height="38" Margin="0,12,0,0" Padding="6,0,6,0"
                 VerticalContentAlignment="Center"
                 BorderBrush="#1F74C8" BorderThickness="2"/>
        <StackPanel x:Name="fields" Visibility="Collapsed" Margin="0,8,0,0"/>
        <TextBlock x:Name="note" Visibility="Collapsed" FontSize="14" FontWeight="SemiBold" TextWrapping="Wrap"
                   MinHeight="42" LineHeight="21" Margin="0,12,0,0"/>
      </StackPanel>
    </Grid>
  </DockPanel>
</Window>
"""

TOAST_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="CI Tools" Width="390" SizeToContent="Height" WindowStyle="None" AllowsTransparency="True"
        Background="Transparent" ResizeMode="NoResize" ShowInTaskbar="False" ShowActivated="False"
        FontFamily="Segoe UI" FontSize="14" Foreground="#1D2330" Cursor="Hand">
  <Border Margin="12" CornerRadius="8" Background="White">
    <Border.Effect>
      <DropShadowEffect BlurRadius="14" ShadowDepth="3" Opacity="0.3"/>
    </Border.Effect>
    <Border x:Name="edge" BorderBrush="#2E8B57" BorderThickness="5,0,0,0" CornerRadius="8">
      <StackPanel Margin="14,10,12,10">
        <DockPanel>
          <TextBlock x:Name="t_close" DockPanel.Dock="Right" Text="&#x2715;" FontSize="12" Foreground="#8A93A0"
                     Margin="8,2,0,0"/>
          <TextBlock x:Name="t_head" FontWeight="Bold" FontSize="15" TextWrapping="Wrap"/>
        </DockPanel>
        <TextBlock x:Name="t_body" Foreground="#333B48" TextWrapping="Wrap" Margin="0,2,0,0"/>
        <Border x:Name="t_track" Height="3" Background="#E4E7EC" CornerRadius="2" Margin="0,8,0,0">
          <Border x:Name="t_bar" Height="3" Background="#2E8B57" CornerRadius="2" RenderTransformOrigin="0,0.5"/>
        </Border>
      </StackPanel>
    </Border>
  </Border>
</Window>
"""

BAR_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="CI Tools" SizeToContent="WidthAndHeight" WindowStyle="None" AllowsTransparency="True"
        Background="Transparent" ResizeMode="NoResize" ShowInTaskbar="False" ShowActivated="False"
        FontFamily="Segoe UI" FontSize="14" Foreground="#1D2330">
  <Border Margin="12" CornerRadius="22" Background="White" Padding="14,6,7,6">
    <Border.Effect>
      <DropShadowEffect BlurRadius="14" ShadowDepth="3" Opacity="0.3"/>
    </Border.Effect>
    <StackPanel Orientation="Horizontal">
      <Border x:Name="bar_badge" Background="#D93A2B" CornerRadius="4" Padding="5,1" Margin="0,0,8,0"
              VerticalAlignment="Center">
        <TextBlock Text="CI" Foreground="White" FontWeight="Bold" FontSize="11"/>
      </Border>
      <TextBlock x:Name="bar_tool" FontWeight="Bold" VerticalAlignment="Center" Margin="0,0,12,0"/>
      <TextBlock x:Name="bar_prompt" VerticalAlignment="Center" Margin="0,0,12,0"/>
      <Border x:Name="bar_count_box" Background="#1F74C8" CornerRadius="11" Padding="9,1" Margin="0,0,8,0"
              VerticalAlignment="Center" Visibility="Collapsed">
        <TextBlock x:Name="bar_count" Foreground="White" FontWeight="Bold"/>
      </Border>
      <TextBlock x:Name="bar_last" Foreground="#6B7585" VerticalAlignment="Center" Margin="0,0,12,0"/>
      <Border x:Name="bar_esc" BorderBrush="#CFD4DB" BorderThickness="1" CornerRadius="5" Padding="6,0"
              Margin="0,0,10,0" VerticalAlignment="Center">
        <TextBlock Text="Esc" FontSize="11" FontWeight="SemiBold" Foreground="#555555"/>
      </Border>
      <Button x:Name="bar_done" Cursor="Hand" Focusable="False">
        <Button.Template>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="#EEF1F5" CornerRadius="15" Padding="14,5">
              <TextBlock Text="Done" FontWeight="SemiBold"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#DDE3EA"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Button.Template>
      </Button>
    </StackPanel>
  </Border>
</Window>
"""

CHECK_XAML = u"""
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        xmlns:sh="clr-namespace:System.Windows.Shell;assembly=PresentationFramework"
        Title="CI Tools" Width="680" SizeToContent="Height" MaxHeight="720" WindowStyle="None"
        ResizeMode="NoResize" Background="White" Foreground="#1D2330" FontFamily="Segoe UI" FontSize="14"
        BorderBrush="#C9CED6" BorderThickness="1" ShowInTaskbar="False" WindowStartupLocation="CenterOwner">
  <sh:WindowChrome.WindowChrome>
    <sh:WindowChrome CaptionHeight="42" GlassFrameThickness="0" ResizeBorderThickness="0" CornerRadius="0"
                     UseAeroCaptionButtons="False"/>
  </sh:WindowChrome.WindowChrome>
  <Window.Resources>
    <Style x:Key="Btn" TargetType="Button">
      <Setter Property="MinWidth" Value="96"/>
      <Setter Property="Height" Value="38"/>
      <Setter Property="Margin" Value="10,0,0,0"/>
      <Setter Property="Padding" Value="18,0"/>
      <Setter Property="FontWeight" Value="SemiBold"/>
      <Setter Property="FontSize" Value="15"/>
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Background" Value="White"/>
      <Setter Property="Foreground" Value="#1D2330"/>
      <Setter Property="BorderBrush" Value="#CFD4DB"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" CornerRadius="7" BorderThickness="1" Background="{TemplateBinding Background}"
                    BorderBrush="{TemplateBinding BorderBrush}" Padding="{TemplateBinding Padding}">
              <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Opacity" Value="0.85"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Zoom" TargetType="Button">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="VerticalAlignment" Value="Top"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="#F3F8FD" BorderBrush="#BCD5EF" BorderThickness="1" CornerRadius="6"
                    Padding="11,4">
              <TextBlock Text="Zoom" Foreground="#1F74C8" FontWeight="SemiBold"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#E3EEFA"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
    <Style x:Key="Close" TargetType="Button">
      <Setter Property="Cursor" Value="Hand"/>
      <Setter Property="Template">
        <Setter.Value>
          <ControlTemplate TargetType="Button">
            <Border x:Name="bd" Background="Transparent" Width="42" Height="42">
              <TextBlock Text="&#x2715;" FontSize="13" Foreground="#8A93A0" HorizontalAlignment="Center"
                         VerticalAlignment="Center"/>
            </Border>
            <ControlTemplate.Triggers>
              <Trigger Property="IsMouseOver" Value="True">
                <Setter TargetName="bd" Property="Background" Value="#EEF1F5"/>
              </Trigger>
            </ControlTemplate.Triggers>
          </ControlTemplate>
        </Setter.Value>
      </Setter>
    </Style>
  </Window.Resources>
  <DockPanel>
    <Border DockPanel.Dock="Top" Height="42" BorderBrush="#E4E7EC" BorderThickness="0,0,0,1">
      <DockPanel>
        <Button x:Name="c_close" DockPanel.Dock="Right" Style="{StaticResource Close}"
                sh:WindowChrome.IsHitTestVisibleInChrome="True" IsTabStop="False"/>
        <Border x:Name="c_badge" Background="#D93A2B" CornerRadius="4" Padding="5,1" Margin="14,0,8,0"
                VerticalAlignment="Center">
          <TextBlock Text="CI" Foreground="White" FontWeight="Bold" FontSize="11"/>
        </Border>
        <TextBlock x:Name="c_title" FontSize="14" VerticalAlignment="Center"/>
      </DockPanel>
    </Border>
    <DockPanel DockPanel.Dock="Bottom" Margin="24,14,22,18" LastChildFill="False">
      <TextBlock x:Name="c_build" DockPanel.Dock="Left" FontSize="12" Foreground="#9AA3B0"
                 VerticalAlignment="Center" TextTrimming="CharacterEllipsis" MaxWidth="330"/>
      <StackPanel x:Name="c_buttons" DockPanel.Dock="Right" Orientation="Horizontal"/>
    </DockPanel>
    <StackPanel DockPanel.Dock="Top" Margin="24,16,24,10">
      <TextBlock x:Name="c_head" FontSize="19" FontWeight="Bold" TextWrapping="Wrap"/>
      <TextBlock x:Name="c_sub" Foreground="#6B7585" TextWrapping="Wrap" Margin="0,3,0,0"/>
      <WrapPanel x:Name="c_chips" Margin="0,8,0,0"/>
    </StackPanel>
    <ScrollViewer VerticalScrollBarVisibility="Auto" MaxHeight="460">
      <StackPanel x:Name="c_rows"/>
    </ScrollViewer>
  </DockPanel>
</Window>
"""


# ---- The tool's windows -------------------------------------------------------------------------
def schedule_grid(win, ctl, values, widths, heading=False):
    """One column definition for both the fixed schedule heading and selectable rows."""
    grid = ctl.Grid()
    for i, (text, width) in enumerate(zip(values, widths)):
        col = ctl.ColumnDefinition()
        col.Width = win.GridLength(width, win.GridUnitType.Star)
        grid.ColumnDefinitions.Add(col)
        cell = ctl.TextBlock()
        cell.Text = text
        cell.FontSize = 14 if heading else 15
        if heading or i == 2:
            cell.FontWeight = win.FontWeights.SemiBold
        cell.Margin = win.Thickness(0, 0, 8, 0)
        cell.VerticalAlignment = win.VerticalAlignment.Center
        cell.TextWrapping = win.TextWrapping.Wrap
        ctl.Grid.SetColumn(cell, i)
        grid.Children.Add(cell)
    return grid


class UI(object):
    def __init__(self, title, build=None, dev=False):
        self.title = title
        self.build = build
        self.dev = dev
        self.errors = []            # why a window fell back to the plain one (UI Preview lists them)

    # -- shared bits
    def _fail(self, what, ex):
        self.errors.append(u"{}: {}".format(what, ut.label_of(ex).split(u"\n")[0]))

    def _owner(self, w):
        """Revit's window is the owner: ours stays on top of Revit, centered on it, not on other apps."""
        W = _wpf()
        try:
            W.interop.WindowInteropHelper(w).Owner = _revit_hwnd()
        except Exception as ex:
            self._fail("owner", ex)
            w.WindowStartupLocation = W.win.WindowStartupLocation.CenterScreen

    def _new_button(self, w, label, primary, panel, style="Btn"):
        W = _wpf()
        b = W.ctl.Button()
        b.Style = w.FindResource(style)
        b.Content = label
        if primary:
            b.Background = W.brush(ut.accent(self.dev))
            b.BorderBrush = W.brush(ut.accent(self.dev))
            b.Foreground = W.brush("#FFFFFF")
        panel.Children.Add(b)
        return b

    def _frame(self, head, body, kind):
        """The common window: title bar, icon, heading, details, footer. Returns (window, find)."""
        W = _wpf()
        w = W.load(FRAME_XAML)
        c = w.FindName
        k = ut.kind(kind)
        glyph, color = ut.KINDS[k][0], ut.KINDS[k][1]
        w.Title = self.title
        c("title_text").Text = self.title
        c("badge").Background = W.brush(ut.badge_color(self.dev))
        c("icon").Background = W.brush(color)
        c("icon_text").Text = glyph
        c("head").Text = head
        if body:
            c("body").Text = body
        else:
            c("body").Visibility = W.win.Visibility.Collapsed
        c("build_text").Text = ut.footer(self.build)
        self._owner(w)
        return w, c

    def _run(self, w, c, buttons, default_result=None, on_ok=None):
        """Footer buttons (the last is the main one), Esc and the close box; shows the window and
        returns the label clicked (on_ok(label) can turn it into the result)."""
        W = _wpf()
        state = {"result": default_result}

        def finish(label):
            try:
                state["result"] = on_ok(label) if on_ok is not None else label
            except Exception as ex:
                self._fail("result", ex)
                state["result"] = None
            w.Close()

        def clicker(label):
            return lambda s, e: finish(label)

        for i, label in enumerate(buttons):
            primary = i == len(buttons) - 1 and label != u"Cancel"
            b = self._new_button(w, label, primary, c("buttons"))
            if primary:
                b.IsDefault = True
            if label == u"Cancel":
                b.Click += lambda s, e: w.Close()
            else:
                b.Click += clicker(label)
        c("b_close").Click += lambda s, e: w.Close()

        def key(s, e):
            if e.Key == W.inp.Key.Escape:
                e.Handled = True
                w.Close()
        w.PreviewKeyDown += key
        w.ShowDialog()
        return state["result"]

    # -- public calls
    def message(self, msg, body=None, kind="info", buttons=None):
        """An OK box. msg: first line bold, the rest below (or msg + body). buttons: labels, the last is
        the main one (Enter). Returns the label clicked, or None if closed with Esc or the close box."""
        head, body = ut.split_message(msg, body)
        buttons = list(buttons or [u"OK"])
        try:
            w, c = self._frame(head, body, kind)
        except Exception as ex:
            self._fail("message", ex)
            return self._plain_alert(head, body, buttons)
        return self._run(w, c, buttons)

    def stop(self, msg, body=None, kind="info"):
        """An OK box, then the script ends (like forms.alert(..., exitscript=True))."""
        self.message(msg, body, kind)
        sys.exit()

    def choice(self, msg, options, body=None, kind="warn", cancel=True):
        """Big option buttons with a hint line; the first is the default (Enter).
        options: labels or (label, hint) pairs. Returns the label picked, or None."""
        head, body = ut.split_message(msg, body)
        opts = [(o, u"") if not isinstance(o, tuple) else (o[0], o[1] or u"") for o in options]
        try:
            W = _wpf()
            w, c = self._frame(head, body, kind)
            c("choices").Visibility = W.win.Visibility.Visible
            picked = {"label": None}

            def chooser(label):
                def go(s, e):
                    picked["label"] = label
                    w.Close()
                return go

            first = None
            for i, (label, hint) in enumerate(opts):
                b = W.ctl.Button()
                b.Style = w.FindResource("Cmd")
                sp = W.ctl.StackPanel()
                t1 = W.ctl.TextBlock()
                t1.Text = label
                t1.FontSize = 16
                t1.FontWeight = W.win.FontWeights.SemiBold
                t1.Foreground = W.brush(ut.accent(self.dev))
                sp.Children.Add(t1)
                if hint:
                    t2 = W.ctl.TextBlock()
                    t2.Text = hint
                    t2.FontSize = 13
                    t2.Foreground = W.brush(ut.MUTED)
                    sp.Children.Add(t2)
                b.Content = sp
                if i == 0:
                    b.Background = W.brush(ut.SELECT)
                    b.BorderBrush = W.brush(ut.accent(self.dev))
                    b.IsDefault = True
                    first = b
                b.Click += chooser(label)
                c("choices").Children.Add(b)
            if first is not None:
                w.Loaded += lambda s, e: first.Focus()
        except Exception as ex:
            self._fail("choice", ex)
            return self._plain_alert(head, body, [o[0] for o in opts], cancel=cancel)
        self._run(w, c, [u"Cancel"] if cancel else [])
        return picked["label"]

    def pick(self, msg, items, body=None, button=u"OK", label=None, hint=None, kind="ask", search_hints=False):
        """A searchable list; returns the item picked (Enter, double-click or the button), or None.
        label(item) / hint(item): the row's text and its gray second line. The search matches the row's
        text only, unless search_hints=True."""
        head, body = ut.split_message(msg, body)
        label = label or ut.label_of
        entries = [(label(x), (hint(x) if hint else u"") or u"", x) for x in items]
        try:
            W = _wpf()
            w, c = self._frame(head, body, kind)
            lst, box = c("items"), c("search")
            lst.Visibility = W.win.Visibility.Visible
            if len(entries) > 6:
                c("search_box").Visibility = W.win.Visibility.Visible
                c("count_text").Visibility = W.win.Visibility.Visible
            shown = []

            def fill(query):
                del shown[:]
                lst.Items.Clear()
                for e in ut.filter_items(entries, query, search_hints):
                    shown.append(e)
                    it = W.ctl.ListBoxItem()
                    sp = W.ctl.StackPanel()
                    t1 = W.ctl.TextBlock()
                    t1.Text = e[0]
                    t1.FontSize = 15
                    sp.Children.Add(t1)
                    if e[1]:
                        t2 = W.ctl.TextBlock()
                        t2.Text = e[1]
                        t2.FontSize = 12
                        t2.Foreground = W.brush(ut.MUTED)
                        sp.Children.Add(t2)
                    it.Content = sp
                    lst.Items.Add(it)
                if shown:
                    lst.SelectedIndex = 0
                c("count_text").Text = u"{} of {}".format(len(shown), len(entries))
                c("search_hint").Visibility = (W.win.Visibility.Collapsed if query
                                               else W.win.Visibility.Visible)

            def typed(s, e):
                fill(box.Text)

            def arrows(s, e):
                if e.Key == W.inp.Key.Down and lst.SelectedIndex < len(shown) - 1:
                    lst.SelectedIndex = lst.SelectedIndex + 1
                    lst.ScrollIntoView(lst.SelectedItem)
                    e.Handled = True
                elif e.Key == W.inp.Key.Up and lst.SelectedIndex > 0:
                    lst.SelectedIndex = lst.SelectedIndex - 1
                    lst.ScrollIntoView(lst.SelectedItem)
                    e.Handled = True

            def chosen(lbl):
                i = lst.SelectedIndex
                return shown[i][2] if 0 <= i < len(shown) else None

            def double(s, e):
                res["item"] = chosen(None)
                w.Close()

            res = {"item": None}
            box.TextChanged += typed
            box.PreviewKeyDown += arrows
            lst.MouseDoubleClick += double
            fill(u"")
            if len(entries) > 6:
                w.Loaded += lambda s, e: box.Focus()
            else:
                w.Loaded += lambda s, e: lst.Focus()
        except Exception as ex:
            self._fail("pick", ex)
            return self._plain_pick(head, entries, button)
        got = self._run(w, c, [u"Cancel", button], on_ok=chosen)
        return res["item"] if res["item"] is not None else got

    def ask_text(self, msg, body=None, default=u"", button=u"OK", kind="ask"):
        """A one-line text box; returns the text, or None if cancelled."""
        head, body = ut.split_message(msg, body)
        try:
            W = _wpf()
            w, c = self._frame(head, body, kind)
            box = c("text_box")
            box.Visibility = W.win.Visibility.Visible
            box.Text = default or u""

            def ready(s, e):
                box.Focus()
                box.SelectAll()
            w.Loaded += ready
        except Exception as ex:
            self._fail("ask_text", ex)
            return self._plain_text(head, body, default)
        return self._run(w, c, [u"Cancel", button], on_ok=lambda lbl: box.Text)

    def form(self, msg, fields, change, body=None, button=u"Start", focus=None, kind="ask"):
        """Several drop-downs and text boxes in one window, with a line below them that follows what is
        typed. Returns {key: value} (all text), or None if cancelled.
        fields: dicts with key, label, value, options (a list = drop-down, None = text box) and beside
        (True = on the same line as the field before it).
        change(values, key) is called when a box changes and returns what to update: options {key: list},
        values {key: text}, note (the line below) and ok (False = red note, the button is off).
        focus: the key of the text box to start in."""
        head, body = ut.split_message(msg, body)
        state = dict((f["key"], f["value"]) for f in fields)
        try:
            W = _wpf()
            w, c = self._frame(head, body, kind)
            c("fields").Visibility = W.win.Visibility.Visible
            c("note").Visibility = W.win.Visibility.Visible
            boxes, options, busy = {}, {}, {"on": True, "ok": False}

            def show_options(key, opts):
                options[key] = list(opts)
                boxes[key].Items.Clear()
                for o in options[key]:
                    boxes[key].Items.Add(o)

            def show_value(key, value):
                state[key] = value
                if key in options:
                    boxes[key].SelectedIndex = options[key].index(value) if value in options[key] else -1
                elif boxes[key].Text != (value or u""):
                    boxes[key].Text = value or u""

            def apply(key):
                """Tells the tool what changed and shows its answer (busy: our own edits don't count)."""
                busy["on"] = True
                try:
                    up = change(dict(state), key)
                    for k, opts in (up.get("options") or {}).items():
                        if k in boxes:
                            show_options(k, opts)
                            show_value(k, state.get(k))
                    for k, value in (up.get("values") or {}).items():
                        if k in boxes:
                            show_value(k, value)
                    busy["ok"] = bool(up.get("ok"))
                    c("note").Text = up.get("note") or u""
                except Exception as ex:
                    self._fail("form", ex)
                    busy["ok"] = False
                    c("note").Text = u"Something went wrong: {}".format(ut.label_of(ex).split(u"\n")[0])
                finally:
                    busy["on"] = False
                c("note").Foreground = W.brush(ut.accent(self.dev) if busy["ok"] else ut.RED)
                for b in c("buttons").Children:
                    if b.Content == button:
                        b.IsEnabled = busy["ok"]
                        b.Opacity = 1.0 if busy["ok"] else 0.4

            def changed(key):
                def go(s, e):
                    if busy["on"]:
                        return
                    if key in options:
                        i = boxes[key].SelectedIndex
                        if not 0 <= i < len(options[key]):
                            return
                        state[key] = options[key][i]
                    else:
                        state[key] = boxes[key].Text
                    apply(key)
                return go

            line = None
            for n, f in enumerate(fields):
                key, beside = f["key"], f.get("beside") and line is not None
                if not beside:
                    line = W.ctl.Grid()
                    line.Margin = W.win.Thickness(0, 6, 0, 0)
                    pair = n + 1 < len(fields) and fields[n + 1].get("beside")
                    for width in [W.win.GridLength(104), W.win.GridLength(1, W.win.GridUnitType.Star)] + (
                            [W.win.GridLength(58), W.win.GridLength(1, W.win.GridUnitType.Star)] if pair else []):
                        col = W.ctl.ColumnDefinition()
                        col.Width = width
                        line.ColumnDefinitions.Add(col)
                    c("fields").Children.Add(line)
                label = W.ctl.TextBlock()
                label.Text = f["label"]
                label.FontSize = 14
                label.VerticalAlignment = W.win.VerticalAlignment.Center
                label.Margin = W.win.Thickness(16 if beside else 0, 0, 0, 0)
                box = W.ctl.TextBox() if f.get("options") is None else W.ctl.ComboBox()
                box.Height = 32
                box.VerticalContentAlignment = W.win.VerticalAlignment.Center
                box.Padding = W.win.Thickness(6, 0, 6, 0)
                boxes[key] = box
                W.ctl.Grid.SetColumn(label, 2 if beside else 0)
                W.ctl.Grid.SetColumn(box, 3 if beside else 1)
                line.Children.Add(label)
                line.Children.Add(box)
                if f.get("options") is not None:
                    show_options(key, f["options"])
                show_value(key, f["value"])
                if f.get("options") is None:
                    box.TextChanged += changed(key)
                else:
                    box.SelectionChanged += changed(key)

            def ready(s, e):
                apply("")                               # the first preview; also sets the button on or off
                if focus in boxes:
                    boxes[focus].Focus()
                    if focus not in options:
                        boxes[focus].CaretIndex = len(boxes[focus].Text)
            w.Loaded += ready
        except Exception as ex:
            self._fail("form", ex)
            return self._plain_form(head, fields, change)
        return self._run(w, c, [u"Cancel", button], on_ok=lambda lbl: dict(state) if busy["ok"] else None)

    def toast(self, msg, body=None, kind="ok", seconds=None):
        """A small card at the bottom right of Revit that needs no click. Done/info close themselves after
        4 s; warnings and errors stay until clicked. A new toast replaces the one showing."""
        head, body = ut.split_message(msg, body)
        secs = ut.toast_seconds(kind, seconds)
        try:
            W = _wpf()
            w = W.load(TOAST_XAML)
            c = w.FindName
            color = ut.KINDS[ut.kind(kind)][1]
            c("edge").BorderBrush = W.brush(color)
            c("t_bar").Background = W.brush(color)
            c("t_head").Text = head
            if body:
                c("t_body").Text = body
            else:
                c("t_body").Visibility = W.win.Visibility.Collapsed
            if secs is None:
                c("t_track").Visibility = W.win.Visibility.Collapsed
            else:
                c("t_close").Visibility = W.win.Visibility.Collapsed
            self._owner(w)
            old = _live.pop("toast", None)
            if old is not None:
                _close(old)
            w.MouseLeftButtonUp += lambda s, e: _close(w)
            _live["toast"] = w
            self._show_at(w, "window", "bottom-right")
            if secs is not None:
                t = W.threading.DispatcherTimer()
                t.Interval = W.System.TimeSpan.FromSeconds(secs)

                def tick(s, e):
                    t.Stop()
                    _close(w)
                t.Tick += tick
                t.Start()
                _live["toast_timer"] = t
                try:
                    st = W.media.ScaleTransform(1.0, 1.0)
                    c("t_bar").RenderTransform = st
                    a = W.anim.DoubleAnimation(1.0, 0.0, W.win.Duration(W.System.TimeSpan.FromSeconds(secs)))
                    st.BeginAnimation(W.media.ScaleTransform.ScaleXProperty, a)
                except Exception:
                    pass
            return True
        except Exception as ex:
            self._fail("toast", ex)
        try:
            _forms().toast(u"{}\n{}".format(head, body) if body else head, title=self.title)
        except Exception:
            pass
        return False

    def click_bar(self, prompt, verb=u"swapped"):
        """The floating bar at the top of the view during click mode. Always returns a bar; if ours
        can't open, it's one that does nothing (Revit's status bar prompt still shows).
        verb: what the count means, as in "3 swapped, last: ..."."""
        try:
            return ClickBar(self, prompt, verb)
        except Exception as ex:
            self._fail("click bar", ex)
            return _NoBar()

    def work_bar(self, text):
        """The same bar for a long job that keeps Revit busy: bar.step(text, percent) says what runs now,
        bar.close() in a finally. Always returns a bar (one that does nothing if ours can't open)."""
        try:
            return WorkBar(self, text)
        except Exception as ex:
            self._fail("work bar", ex)
            return _NoBar()

    def check_list(self, msg, rows, sub=None, report=None):
        """A window that stays open and doesn't block Revit, one row per thing to check; clicking a row
        selects those parts and zooms to them. rows: dicts with kind ('err'/'warn'), badge, title,
        detail, ids. report: a file path for the Open report button."""
        rows = ut.check_rows(rows)
        if sub is None:
            sub = u"Click a row to select those parts and zoom to them."
        try:
            CheckList(self, msg, rows, sub, report)
            return True
        except Exception as ex:
            self._fail("check list", ex)
        self._plain_check(msg, rows, sub)
        return False

    def open_path(self, path):
        try:
            _wpf().open_path(path)
            return True
        except Exception as ex:
            self._fail("open", ex)
            return False

    # -- the plain pyRevit windows (fallbacks)
    def _plain_alert(self, head, body, buttons, cancel=False):
        text = head + (u"\n\n" + body if body else u"")
        if self.build:
            text += u"\n\n[" + ut.footer(self.build) + u"]"
        f = _forms()
        if len(buttons) > 1 or cancel and buttons:
            return f.alert(text, title=self.title, options=list(buttons), cancel=cancel)
        ok = f.alert(text, title=self.title)
        return buttons[0] if ok and buttons else None

    def _plain_pick(self, head, entries, button):
        labels = [e[0] for e in entries]
        got = _forms().SelectFromList.show(labels, title=u"{}: {}".format(self.title, head),
                                           button_name=button, multiselect=False)
        for e in entries:
            if e[0] == got:
                return e[2]
        return None

    def _plain_text(self, head, body, default):
        return _forms().ask_for_string(default=default or u"", prompt=head + (u"\n" + body if body else u""),
                                       title=self.title)

    def _plain_form(self, head, fields, change):
        """The form's boxes one after another in plain windows."""
        state = dict((f["key"], f["value"]) for f in fields)
        options = dict((f["key"], f["options"]) for f in fields if f.get("options") is not None)
        for f in fields:
            key = f["key"]
            if key in options:
                if len(options[key]) > 1:
                    got = _forms().SelectFromList.show(list(options[key]), title=u"{}: {}".format(self.title, f["label"]),
                                                       button_name=u"OK", multiselect=False)
                else:
                    got = options[key][0] if options[key] else None
            else:
                got = _forms().ask_for_string(default=state[key] or u"", prompt=f["label"], title=self.title)
            if got is None:
                return None
            state[key] = got
            up = change(dict(state), key)
            options.update(up.get("options") or {})
            state.update(up.get("values") or {})
        if up.get("ok"):
            return state
        self._plain_alert(head, up.get("note"), [u"OK"])
        return None

    def _plain_check(self, msg, rows, sub):
        try:
            from pyrevit import script
            out = script.get_output()

            def link(ids):
                from Autodesk.Revit.DB import ElementId
                return out.linkify([ElementId(n) for n in ids], title=u"select and zoom")
            out.set_title(u"{}: Check These".format(self.title))
            out.print_md(u"### {}: {}".format(self.title, msg))
            out.print_md(sub)
            for line in ut.check_lines(rows, link):
                out.print_md(line)
        except Exception as ex:
            self._fail("plain check list", ex)

    # -- placing small windows over Revit
    def _show_at(self, w, where_rect, where):
        """Shows w (not activated) in Revit's window ('window') or the active view ('view')."""
        W = _wpf()
        w.Left, w.Top = -30000, -30000
        w.Show()
        try:
            rect = _revit_rect(where_rect)
            src = W.win.PresentationSource.FromVisual(w)
            m = src.CompositionTarget.TransformFromDevice
            p1 = m.Transform(W.win.Point(rect[0], rect[1]))
            p2 = m.Transform(W.win.Point(rect[2], rect[3]))
            r = (p1.X, p1.Y, p2.X, p2.Y)
        except Exception:
            wa = W.win.SystemParameters.WorkArea
            r = (wa.Left, wa.Top, wa.Right, wa.Bottom)
        w.UpdateLayout()
        w.Left, w.Top = ut.place(r, (w.ActualWidth, w.ActualHeight), where)


def _revit_hwnd():
    """Revit's main window handle."""
    app = _revit()
    if app is not None:
        try:
            return app.uiapp.MainWindowHandle
        except Exception:
            pass
    return _wpf().diag.Process.GetCurrentProcess().MainWindowHandle


def _close(w):
    try:
        w.Close()
    except Exception:
        pass


def _revit_rect(which):
    """(left, top, right, bottom) in screen pixels of the active view ('view') or Revit's window."""
    app = _revit()
    if which == "view":
        try:
            uidoc = app.uidoc
            vid = uidoc.ActiveView.Id
            for uv in uidoc.GetOpenUIViews():
                if uv.ViewId.Equals(vid):
                    r = uv.GetWindowRectangle()
                    return (r.Left, r.Top, r.Right, r.Bottom)
        except Exception:
            pass
    r = app.uiapp.MainWindowExtents
    return (r.Left, r.Top, r.Right, r.Bottom)


class _NoBar(object):
    done = False

    def update(self, count=0, last=None, prompt=None):
        pass

    def step(self, text, percent):
        pass

    def close(self):
        pass


class ClickBar(object):
    """The click-mode bar. Clicking it doesn't take the focus from Revit; Done presses Esc for you."""
    def __init__(self, ui, prompt, verb=u"swapped"):
        W = _wpf()
        self.ui, self.done, self.verb = ui, False, verb
        w = self.w = W.load(BAR_XAML)
        self.c = c = w.FindName
        c("bar_badge").Background = W.brush(ut.badge_color(ui.dev))
        c("bar_count_box").Background = W.brush(ut.accent(ui.dev))
        c("bar_tool").Text = ui.title
        self.prompt = prompt
        c("bar_done").Click += self._done
        ui._owner(w)
        old = _live.pop("bar", None)
        if old is not None:
            _close(old)
        _live["bar"] = w
        self.update(0)
        ui._show_at(w, "view", "top-center")
        self._no_activate()

    def _no_activate(self):
        """Clicks on the bar leave Revit active (WM_MOUSEACTIVATE -> MA_NOACTIVATE), so Esc still reaches
        Revit's pick. If this can't be set up, Done still gives Revit the focus back first."""
        W = _wpf()
        try:
            src = W.interop.HwndSource.FromHwnd(W.interop.WindowInteropHelper(self.w).Handle)

            def hook(hwnd, msg, wparam, lparam, handled):
                try:
                    if msg == 0x0021:
                        handled.Value = True
                        return W.System.IntPtr(3)
                except Exception:
                    pass
                return W.System.IntPtr.Zero
            self._hook = W.interop.HwndSourceHook(hook)
            src.AddHook(self._hook)
            _live["bar_hook"] = self._hook
        except Exception as ex:
            self.ui._fail("bar focus", ex)

    def _done(self, s, e):
        self.done = True
        try:
            self.c("bar_prompt").Text = u"Finishing..."      # shows the click arrived, even if Revit lags
        except Exception:
            pass
        try:
            _wpf().send_esc(_revit_hwnd())
        except Exception as ex:
            self.ui._fail("done", ex)

    def update(self, count=0, last=None, prompt=None):
        try:
            W = _wpf()
            if prompt is not None:
                self.prompt = prompt
            p, n, l = ut.bar_parts(self.prompt, count, last, self.verb)
            self.c("bar_prompt").Text = p
            self.c("bar_count").Text = n
            self.c("bar_count_box").Visibility = W.win.Visibility.Visible if n else W.win.Visibility.Collapsed
            self.c("bar_last").Text = l
        except Exception as ex:
            self.ui._fail("bar update", ex)

    def close(self):
        _close(self.w)
        if _live.get("bar") is self.w:
            _live.pop("bar", None)


class WorkBar(ClickBar):
    """The bar without Esc and Done: what a long job is doing, and how far along it is."""
    def __init__(self, ui, text):
        ClickBar.__init__(self, ui, text)
        gone = _wpf().win.Visibility.Collapsed
        self.c("bar_esc").Visibility = gone
        self.c("bar_done").Visibility = gone
        self.step(text, 0)

    def step(self, text, percent):
        try:
            W = _wpf()
            self.c("bar_prompt").Text = text
            self.c("bar_count").Text = u"{}%".format(int(max(0, min(100, percent))))
            self.c("bar_count_box").Visibility = W.win.Visibility.Visible
            # the script keeps Revit's thread busy, so ask for the repaint now
            self.w.Dispatcher.Invoke(W.System.Action(lambda: None), W.threading.DispatcherPriority.Render)
        except Exception as ex:
            if not [e for e in self.ui.errors if e.startswith(u"work bar")]:       # once, not at every step
                self.ui._fail("work bar", ex)


def _zoom_event():
    """An ExternalEvent that selects and zooms to element ids (a modeless window can't touch the model
    directly). Must be made while the script runs (Revit API context)."""
    from Autodesk.Revit.UI import IExternalEventHandler, ExternalEvent

    class ZoomTo(IExternalEventHandler):
        def __init__(self):
            self.ids = []

        def Execute(self, uiapp):
            try:
                from Autodesk.Revit.DB import ElementId
                from System.Collections.Generic import List
                uidoc = uiapp.ActiveUIDocument
                ids = List[ElementId]()
                for n in self.ids:
                    eid = ElementId(n)
                    if uidoc.Document.GetElement(eid) is not None:
                        ids.Add(eid)
                if ids.Count:
                    uidoc.Selection.SetElementIds(ids)
                    uidoc.ShowElements(ids)
            except Exception:
                pass

        def GetName(self):
            return "CI Tools: select and zoom"

    h = ZoomTo()
    return h, ExternalEvent.Create(h)


class CheckList(object):
    """The "Check These" window."""
    def __init__(self, ui, msg, rows, sub, report):
        W = _wpf()
        self.ui = ui
        self.handler, self.event = _zoom_event()
        w = self.w = W.load(CHECK_XAML)
        c = w.FindName
        w.Title = u"{}: Check These".format(ui.title)
        c("c_title").Text = w.Title
        c("c_badge").Background = W.brush(ut.badge_color(ui.dev))
        c("c_head").Text = msg
        c("c_sub").Text = sub
        foot = ut.footer(ui.build)
        if report:
            foot += u" \u00b7 report: " + report.replace(u"\\", u"/").split(u"/")[-1]
        c("c_build").Text = foot
        for text, k in ut.check_chips(rows):
            chip = W.ctl.Border()
            chip.CornerRadius = W.win.CornerRadius(11)
            chip.Padding = W.win.Thickness(10, 2, 10, 2)
            chip.Margin = W.win.Thickness(0, 0, 8, 0)
            chip.Background = W.brush(ut.KINDS[k][2])
            t = W.ctl.TextBlock()
            t.Text = text
            t.FontSize = 12
            t.FontWeight = W.win.FontWeights.SemiBold
            t.Foreground = W.brush(ut.KINDS[k][3])
            chip.Child = t
            c("c_chips").Children.Add(chip)
        self.row_borders = []
        for r in rows:
            c("c_rows").Children.Add(self._row(r))
        if report:
            b = ui._new_button(w, u"Open report", False, c("c_buttons"))
            b.Click += lambda s, e: ui.open_path(report)
        b = ui._new_button(w, u"Close", True, c("c_buttons"))
        b.Click += lambda s, e: _close(w)
        c("c_close").Click += lambda s, e: _close(w)
        ui._owner(w)
        _live.setdefault("checks", []).append(self)

        def closed(s, e):
            try:
                _live["checks"].remove(self)
            except Exception:
                pass
        w.Closed += closed
        w.Show()

    def _row(self, r):
        W = _wpf()
        row = W.ctl.Border()
        row.BorderBrush = W.brush(ut.LINE)
        row.BorderThickness = W.win.Thickness(0, 1, 0, 0)
        row.Padding = W.win.Thickness(24, 10, 24, 10)
        row.Background = W.brush("#FFFFFF")
        g = W.ctl.Grid()
        for width in (W.win.GridLength.Auto, W.win.GridLength(1, W.win.GridUnitType.Star), W.win.GridLength.Auto):
            cd = W.ctl.ColumnDefinition()
            cd.Width = width
            g.ColumnDefinitions.Add(cd)
        soft, fg = ut.KINDS[r["kind"]][2], ut.KINDS[r["kind"]][3]
        badge = W.ctl.Border()
        badge.Background = W.brush(soft)
        badge.CornerRadius = W.win.CornerRadius(4)
        badge.Padding = W.win.Thickness(6, 2, 6, 2)
        badge.Width = 112
        badge.VerticalAlignment = W.win.VerticalAlignment.Top
        badge.Margin = W.win.Thickness(0, 2, 0, 0)
        bt = W.ctl.TextBlock()
        bt.Text = r["badge"]
        bt.FontSize = 11
        bt.FontWeight = W.win.FontWeights.Bold
        bt.Foreground = W.brush(fg)
        bt.HorizontalAlignment = W.win.HorizontalAlignment.Center
        badge.Child = bt
        mid = W.ctl.StackPanel()
        mid.Margin = W.win.Thickness(12, 0, 12, 0)
        t1 = W.ctl.TextBlock()
        t1.Text = r["title"]
        t1.FontSize = 15
        t1.FontWeight = W.win.FontWeights.SemiBold
        t1.TextWrapping = W.win.TextWrapping.Wrap
        mid.Children.Add(t1)
        if r["detail"]:
            t2 = W.ctl.TextBlock()
            t2.Text = r["detail"]
            t2.Foreground = W.brush(ut.MUTED)
            t2.TextWrapping = W.win.TextWrapping.Wrap
            mid.Children.Add(t2)
        W.ctl.Grid.SetColumn(badge, 0)
        W.ctl.Grid.SetColumn(mid, 1)
        g.Children.Add(badge)
        g.Children.Add(mid)
        if r["ids"]:
            z = W.ctl.Button()
            z.Style = self.w.FindResource("Zoom")
            W.ctl.Grid.SetColumn(z, 2)
            g.Children.Add(z)
            z.Click += lambda s, e: self.zoom(r, row)
            row.Cursor = W.inp.Cursors.Hand
            row.MouseLeftButtonUp += lambda s, e: self.zoom(r, row)
        row.Child = g
        self.row_borders.append(row)
        return row

    def zoom(self, r, row):
        W = _wpf()
        for b in self.row_borders:
            b.Background = W.brush("#FFFFFF")
        row.Background = W.brush(ut.SELECT)
        self.handler.ids = list(r["ids"])
        self.event.Raise()
