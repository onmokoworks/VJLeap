import multiprocessing
import pygame
import sys
import os
import glob
import random
import math
import time
import tkinter as tk
from tkinter import filedialog
import numpy as np
from leap_native import LeapNativeClient

MAX_TEXTURE_SIZE = 512

# Leap coordinate to screen mapping
LEAP_X_MIN, LEAP_X_MAX = -200.0, 200.0
LEAP_Y_MIN, LEAP_Y_MAX = 50.0, 400.0


def prescale(surface):
    w, h = surface.get_size()
    if w <= MAX_TEXTURE_SIZE and h <= MAX_TEXTURE_SIZE:
        return surface
    ratio = min(MAX_TEXTURE_SIZE / w, MAX_TEXTURE_SIZE / h)
    return pygame.transform.smoothscale(surface, (max(int(w * ratio), 1), max(int(h * ratio), 1)))


def leap_to_screen(lx, ly, sw, sh):
    sx = (lx - LEAP_X_MIN) / (LEAP_X_MAX - LEAP_X_MIN) * sw
    sy = (1.0 - (ly - LEAP_Y_MIN) / (LEAP_Y_MAX - LEAP_Y_MIN)) * sh
    return sx, sy


class VJApp:
    def __init__(self, image_folder):
        pygame.init()
        info = pygame.display.Info()
        self.desktop_w = info.current_w
        self.desktop_h = info.current_h
        self.fullscreen = False
        self.win_w, self.win_h = 1280, 720
        self._apply_display_mode()
        pygame.display.set_caption("VJ Leap")

        self.image_folder = image_folder
        self.images = []
        self._load_images(image_folder)

        self.spawn_rate = 15.0
        self.spawn_accum = 0.0
        self.base_size = 0.2
        self.target_size = 0.2
        self.scatter = 30.0

        self.pos_x = self.screen_w / 2
        self.pos_y = self.screen_h / 2
        self.target_x = self.pos_x
        self.target_y = self.pos_y

        # hand overlay
        self.show_hand = True
        self.palm_screen = (0, 0)
        self.tips_screen = [(0, 0)] * 5

        self.leap = LeapNativeClient()
        self.leap.start()

        self.sharpen_on = False
        self.sharpen_intensity = 0.3

        self.show_hud = True
        self.hud_font = pygame.font.SysFont("Consolas", 16)
        self.clock = pygame.time.Clock()
        self.running = True

        self.overlay = pygame.Surface((self.screen_w, self.screen_h), pygame.SRCALPHA)

    def _apply_display_mode(self):
        if self.fullscreen:
            self.screen_w = self.desktop_w
            self.screen_h = self.desktop_h
            self.screen = pygame.display.set_mode(
                (self.screen_w, self.screen_h), pygame.FULLSCREEN
            )
            pygame.mouse.set_visible(False)
        else:
            self.screen_w = self.win_w
            self.screen_h = self.win_h
            self.screen = pygame.display.set_mode(
                (self.screen_w, self.screen_h), pygame.RESIZABLE
            )
            pygame.mouse.set_visible(True)
        self.overlay = pygame.Surface((self.screen_w, self.screen_h), pygame.SRCALPHA)

    def _toggle_fullscreen(self):
        old = self.screen.copy()
        self.fullscreen = not self.fullscreen
        self._apply_display_mode()
        self.screen.blit(pygame.transform.scale(old, (self.screen_w, self.screen_h)), (0, 0))

    def _load_images(self, folder):
        exts = ("*.png", "*.jpg", "*.jpeg", "*.bmp", "*.gif", "*.webp", "*.tga")
        files = []
        for ext in exts:
            files.extend(glob.glob(os.path.join(folder, ext)))
            files.extend(glob.glob(os.path.join(folder, ext.upper())))
        seen = set()
        unique = []
        for f in sorted(files):
            norm = os.path.normcase(f)
            if norm not in seen:
                seen.add(norm)
                unique.append(f)
        self.images = []
        for f in unique:
            try:
                img = pygame.image.load(f).convert_alpha()
                self.images.append(prescale(img))
            except pygame.error:
                pass
        if not self.images:
            surf = pygame.Surface((200, 200), pygame.SRCALPHA)
            surf.fill((255, 0, 255, 200))
            font = pygame.font.SysFont("Arial", 24)
            text = font.render("No Images", True, (255, 255, 255))
            surf.blit(text, text.get_rect(center=(100, 100)))
            self.images.append(surf)

    def run(self):
        try:
            while self.running:
                dt = self.clock.tick(60) / 1000.0
                self._handle_events()
                self._update(dt)
                self._draw(dt)
        except Exception as e:
            print(f"Error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            self.leap.stop()
            pygame.quit()

    def _handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            elif event.type == pygame.KEYDOWN:
                self._on_key(event.key, event.mod)
            elif event.type == pygame.MOUSEWHEEL:
                self.target_size = max(0.03, min(1.5, self.target_size + event.y * 0.02))
            elif event.type == pygame.VIDEORESIZE and not self.fullscreen:
                old = self.screen.copy()
                self.win_w, self.win_h = event.w, event.h
                self.screen_w, self.screen_h = event.w, event.h
                self.screen = pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)
                self.overlay = pygame.Surface((event.w, event.h), pygame.SRCALPHA)
                self.screen.blit(pygame.transform.scale(old, (event.w, event.h)), (0, 0))

    def _on_key(self, key, mod):
        if key == pygame.K_ESCAPE or key == pygame.K_q:
            self.running = False
        elif key == pygame.K_F4 and (mod & pygame.KMOD_ALT):
            self.running = False
        elif key == pygame.K_UP:
            self.spawn_rate = min(self.spawn_rate + 5, 120)
        elif key == pygame.K_DOWN:
            self.spawn_rate = max(self.spawn_rate - 5, 1)
        elif key == pygame.K_EQUALS or key == pygame.K_PLUS or key == pygame.K_KP_PLUS:
            self.scatter = min(self.scatter + 10, 400)
        elif key == pygame.K_MINUS or key == pygame.K_KP_MINUS:
            self.scatter = max(self.scatter - 10, 0)
        elif key == pygame.K_SPACE:
            self.screen.fill((0, 0, 0))
        elif key == pygame.K_f and not (mod & pygame.KMOD_ALT):
            self._open_folder_dialog()
        elif key == pygame.K_h:
            self.show_hud = not self.show_hud
        elif key == pygame.K_d:
            self.show_hand = not self.show_hand
        elif key == pygame.K_w:
            self._toggle_fullscreen()
        elif key == pygame.K_s:
            self.sharpen_on = not self.sharpen_on
        elif key == pygame.K_RIGHTBRACKET:
            self.sharpen_intensity = min(self.sharpen_intensity + 0.05, 1.0)
        elif key == pygame.K_LEFTBRACKET:
            self.sharpen_intensity = max(self.sharpen_intensity - 0.05, 0.0)

    def _open_folder_dialog(self):
        pygame.display.iconify()
        pygame.mouse.set_visible(True)
        root = tk.Tk()
        root.withdraw()
        folder = filedialog.askdirectory(title="Select Image Folder")
        root.destroy()
        if folder and os.path.isdir(folder):
            self.image_folder = folder
            self._load_images(folder)
        self._apply_display_mode()
        self.screen.fill((0, 0, 0))

    def _update(self, dt):
        self.leap.ensure_alive()
        if self.leap.has_hand:
            px, py, pz = self.leap.get_palm()
            grab = self.leap.get_grab()
            tips_raw = self.leap.get_fingertips()

            sx, sy = leap_to_screen(px, py, self.screen_w, self.screen_h)
            self.target_x = sx
            self.target_y = sy

            # palm height (py) controls size: higher = bigger
            # typical range: ~100mm (close to sensor) to ~400mm (far up)
            height_norm = max(0.0, min(1.0, (py - 100.0) / 250.0))
            self.target_size = 0.05 + height_norm * 0.6

            self.palm_screen = (int(sx), int(sy))
            self.tips_screen = [
                (int(leap_to_screen(t[0], t[1], self.screen_w, self.screen_h)[0]),
                 int(leap_to_screen(t[0], t[1], self.screen_w, self.screen_h)[1]))
                for t in tips_raw
            ]
        else:
            mx, my = pygame.mouse.get_pos()
            self.target_x = float(mx)
            self.target_y = float(my)

        smooth = 1.0 - math.exp(-12.0 * dt)
        self.pos_x += (self.target_x - self.pos_x) * smooth
        self.pos_y += (self.target_y - self.pos_y) * smooth
        self.base_size += (self.target_size - self.base_size) * smooth

    def _apply_sharpen(self):
        arr = pygame.surfarray.pixels3d(self.screen).astype(np.float32)
        center = arr[1:-1, 1:-1]
        sharpened = (5.0 * center
                     - arr[:-2, 1:-1]
                     - arr[2:, 1:-1]
                     - arr[1:-1, :-2]
                     - arr[1:-1, 2:])
        blended = center + (sharpened - center) * self.sharpen_intensity
        np.clip(blended, 0, 255, out=blended)
        pygame.surfarray.pixels3d(self.screen)[1:-1, 1:-1] = blended.astype(np.uint8)

    def _draw(self, dt):
        if self.sharpen_on:
            self._apply_sharpen()

        self.spawn_accum += self.spawn_rate * dt
        while self.spawn_accum >= 1.0:
            self.spawn_accum -= 1.0
            self._stamp_image()

        # hand overlay + HUD on transparent layer (not accumulated)
        if self.show_hand and self.leap.has_hand:
            self.overlay.fill((0, 0, 0, 0))
            self._draw_hand_overlay()
            if self.show_hud:
                self._draw_hud_on(self.overlay)
            self.screen.blit(self.overlay, (0, 0))
        elif self.show_hud:
            self.overlay.fill((0, 0, 0, 0))
            self._draw_hud_on(self.overlay)
            self.screen.blit(self.overlay, (0, 0))

        pygame.display.flip()

    def _stamp_image(self):
        img = random.choice(self.images)
        orig_w, orig_h = img.get_size()
        size_mult = self.base_size * random.uniform(0.7, 1.3)
        base_px = min(self.screen_w, self.screen_h) * size_mult
        aspect = orig_w / max(orig_h, 1)
        if aspect > 1:
            w = max(int(base_px), 2)
            h = max(int(base_px / aspect), 2)
        else:
            h = max(int(base_px), 2)
            w = max(int(base_px * aspect), 2)

        scaled = pygame.transform.scale(img, (w, h))
        x = int(self.pos_x + random.gauss(0, self.scatter) - w / 2)
        y = int(self.pos_y + random.gauss(0, self.scatter) - h / 2)
        self.screen.blit(scaled, (x, y))

    def _draw_hand_overlay(self):
        palm = self.palm_screen
        tips = self.tips_screen
        color = (255, 255, 255, 140)
        line_color = (255, 255, 255, 80)

        for tip in tips:
            pygame.draw.line(self.overlay, line_color, palm, tip, 2)

        pygame.draw.circle(self.overlay, (255, 255, 255, 60), palm, 12)

        for tip in tips:
            pygame.draw.circle(self.overlay, color, tip, 6)

    def _draw_hud_on(self, surface):
        fps = self.clock.get_fps()
        lines = [
            f"{os.path.basename(self.image_folder)} ({len(self.images)} imgs)  {fps:.0f}fps"
            f"  Rate:{self.spawn_rate:.0f}/s  Size:{self.base_size:.2f}  Scatter:{self.scatter:.0f}px",
            f"Sharpen: {'ON' if self.sharpen_on else 'off'}  Intensity:{self.sharpen_intensity:.2f}",
            f"Leap: {self.leap.status}",
            f"Mode: {'fullscreen' if self.fullscreen else f'window {self.screen_w}x{self.screen_h}'}",
            "ESC:quit W:window F:folder SPACE:clear H:hud D:hand S:sharpen [/]:intensity",
            "Up/Down:rate +/-:scatter Wheel:size",
        ]
        y = 8
        for line in lines:
            surf = self.hud_font.render(line, True, (60, 60, 60))
            surface.blit(surf, (10, y))
            y += 20


def select_folder():
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    folder = filedialog.askdirectory(title="Select Image Folder for VJ")
    root.destroy()
    return folder


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else None
    if not folder or not os.path.isdir(folder):
        folder = select_folder()
    if not folder:
        print("No folder selected.")
        sys.exit(1)
    app = VJApp(folder)
    app.run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
