using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Text;

// The game's prompt slot is 1280 twips wide. Each colored scanline run is
// stored as a rectangle in that space, in the community GTAICN03 format.
public static class ClubPromptArt {
    const int Grid = 256;
    const int Twips = 1280 / Grid;
    static readonly Color Paper = Color.FromArgb(250, 250, 252);
    static readonly Color Ink = Color.FromArgb(21, 23, 29);
    static readonly Color Button = Color.FromArgb(231, 50, 70);
    static readonly string[] MouseArt = { "Mouse1", "Mouse2", "Mouse3", "Mouse4", "Mouse5", "WheelUp", "WheelDown", "MouseMove" };
    static readonly string[] MouseFiles = { "mouse_left", "mouse_right", "mouse_scroll", "mouse_side_back", "mouse_side_forward", "mouse_scroll_up", "mouse_scroll_down", "mouse_move" };

    static void DrawKey(Graphics g, RectangleF box, string label) {
        float side = box.Width;
        float diameter = side * 0.48f;
        using (var path = new GraphicsPath())
        using (var paper = new SolidBrush(Paper))
        using (var ink = new SolidBrush(Ink)) {
            path.AddArc(box.Left, box.Top, diameter, diameter, 180, 90);
            path.AddArc(box.Right - diameter, box.Top, diameter, diameter, 270, 90);
            path.AddArc(box.Right - diameter, box.Bottom - diameter, diameter, diameter, 0, 90);
            path.AddArc(box.Left, box.Bottom - diameter, diameter, diameter, 90, 90);
            path.CloseFigure();
            g.FillPath(paper, path);

            if (label == "Space") {
                float left = box.X + side * 0.17f, right = box.Right - side * 0.17f;
                float top = box.Y + box.Height * 0.38f, bottom = box.Y + box.Height * 0.62f;
                using (var pen = new Pen(ink, box.Height * 0.10f))
                    g.DrawLines(pen, new [] { new PointF(left, top), new PointF(left, bottom),
                                              new PointF(right, bottom), new PointF(right, top) });
                return;
            }
            path.Reset();
            using (var family = new FontFamily("Segoe UI"))
            using (var format = StringFormat.GenericTypographic)
                path.AddString(label, family, (int)FontStyle.Bold, 100, PointF.Empty, format);
            RectangleF bounds = path.GetBounds();
            if (bounds.Width <= 0 || bounds.Height <= 0) return;
            float scale = Math.Min(side * 0.85f / bounds.Width, box.Height * 0.67f / bounds.Height);
            float x = box.Left + (side - bounds.Width * scale) / 2 - bounds.Left * scale;
            float y = box.Top + (box.Height - bounds.Height * scale) / 2 - bounds.Top * scale;
            using (var transform = new Matrix(scale, 0, 0, scale, x, y))
                path.Transform(transform);
            g.FillPath(ink, path);
        }
    }

    static void DrawMouse(Graphics g, ZipArchive art, string file, RectangleF box) {
        using (Stream input = art.GetEntry("key/" + file + ".png").Open())
        using (var sprite = new Bitmap(input)) {
            int left = sprite.Width, top = sprite.Height, right = 0, bottom = 0;
            for (int y = 0; y < sprite.Height; ++y)
                for (int x = 0; x < sprite.Width; ++x)
                    if (sprite.GetPixel(x, y).A >= 16) {
                        left = Math.Min(left, x); top = Math.Min(top, y);
                        right = Math.Max(right, x + 1); bottom = Math.Max(bottom, y + 1);
                    }
            int w = right - left, h = bottom - top;
            if (w <= 0 || h <= 0) throw new InvalidDataException(file);
            float scale = Math.Min(box.Width / w, box.Height / h);
            var target = new RectangleF(box.X + (box.Width - w * scale) / 2,
                                        box.Y + (box.Height - h * scale) / 2, w * scale, h * scale);
            g.DrawImage(sprite, target, new Rectangle(left, top, w, h), GraphicsUnit.Pixel);
        }
    }

    static void Draw(Graphics g, ZipArchive art, string[] keys) {
        int n = keys.Length;
        if (n > 4) throw new InvalidDataException("Too many keys in a prompt");
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        for (int i = 0; i < n; i++) {
            int mouse = Array.IndexOf(MouseArt, keys[i]);
            float side = n == 1 ? (mouse >= 0 ? 214 : 204) : 92;
            float x = (Grid - side) / 2;
            float y = x;
            if (n >= 2) {
                x = 32 + (i % 2) * 100;
                if (n > 2) y = 32 + (i / 2) * 100;
                if (n == 3 && i == 2) x = (Grid - side) / 2;
            }
            var box = new RectangleF(x, y, side, side);
            if (n == 1 && mouse < 0 && keys[i].Length >= 4)
                box = new RectangleF(16, 44, 224, 168);
            if (mouse >= 0) DrawMouse(g, art, MouseFiles[mouse], box);
            else DrawKey(g, box, keys[i]);
        }
    }

    static List<Rectangle> Runs(byte[] pixels, byte color) {
        var result = new List<Rectangle>();
        var open = new Dictionary<int, int>();
        for (int y = 0; y < Grid; y++) {
            var next = new Dictionary<int, int>();
            int x = 0;
            while (x < Grid) {
                if (pixels[y * Grid + x] != color) { x++; continue; }
                int start = x;
                while (x < Grid && pixels[y * Grid + x] == color) x++;
                int key = start * (Grid + 1) + x;
                int index;
                if (open.TryGetValue(key, out index)) {
                    var rect = result[index];
                    rect.Height++;
                    result[index] = rect;
                } else {
                    index = result.Count;
                    result.Add(new Rectangle(start, y, x - start, 1));
                }
                next.Add(key, index);
            }
            open = next;
        }
        return result;
    }

    static void WriteIcon(BinaryWriter writer, ZipArchive art, int id, string[] keys) {
        var pixels = new byte[Grid * Grid];
        using (var bitmap = new Bitmap(Grid, Grid, PixelFormat.Format32bppArgb)) {
            using (Graphics g = Graphics.FromImage(bitmap)) Draw(g, art, keys);
            var bits = bitmap.LockBits(new Rectangle(0, 0, Grid, Grid), ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
            try {
                var row = new byte[Grid * 4];
                for (int y = 0; y < Grid; y++) {
                    Marshal.Copy(IntPtr.Add(bits.Scan0, y * bits.Stride), row, 0, row.Length);
                    for (int x = 0; x < Grid; x++) {
                        int i = x * 4;
                        if (row[i + 3] >= 128)
                            pixels[y * Grid + x] = (byte)(row[i + 1] >= 128 && row[i + 2] <= row[i + 1] + 65 ? 1 : 2);
                    }
                }
            } finally { bitmap.UnlockBits(bits); }
        }
        // Both shape slots exist on the supported prompts. Mixed keyboard/mouse
        // groups share a dark accent so every key remains visible with two layers.
        bool mouseOnly = keys.Length > 0 && Array.TrueForAll(keys, k => Array.IndexOf(MouseArt, k) >= 0);
        writer.Write((ushort)id);
        writer.Write((ushort)2);
        for (byte layer = 1; layer <= 2; layer++) {
            Color color = layer == 1 ? Paper : mouseOnly ? Button : Ink;
            writer.Write(new byte[] { color.R, color.G, color.B, 255 });
            var rectangles = Runs(pixels, layer);
            if (rectangles.Count > 4096) throw new InvalidDataException("Too many rectangles in a prompt");
            writer.Write(rectangles.Count);
            foreach (var rect in rectangles) {
                writer.Write((ushort)(rect.Left * Twips));
                writer.Write((ushort)(rect.Top * Twips));
                writer.Write((ushort)(rect.Right * Twips));
                writer.Write((ushort)(rect.Bottom * Twips));
            }
        }
    }

    public static byte[] Generate(IDictionary<int, string[]> icons, string spriteZip) {
        using (var art = ZipFile.OpenRead(spriteZip))
        using (var buffer = new MemoryStream())
        using (var writer = new BinaryWriter(buffer)) {
            writer.Write(Encoding.ASCII.GetBytes("GTAICN03"));
            writer.Write(icons.Count);
            foreach (var pair in new SortedDictionary<int, string[]>(icons))
                WriteIcon(writer, art, pair.Key, pair.Value);
            return buffer.ToArray();
        }
    }
}
