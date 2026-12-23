import React, { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { ThemeMode } from "../i18n";

export type FxMode = "vivid" | "minimal";

export interface BurstOptions {
  x: number;
  y: number;
  color: string;
  secondaryColor?: string;
  count?: number;
  ring?: boolean;
}

export interface ParticleFieldHandle {
  triggerBurst: (opts: BurstOptions) => void;
}

interface ParticleFieldProps {
  fxMode: FxMode;
  isScanning: boolean;
  theme: ThemeMode;
}

interface AmbientParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  colorIndex: number;
  alpha: number;
  twinklePhase: number;
}

interface SparkParticle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  color: string;
  alpha: number;
  decay: number;
}

interface ShockRing {
  x: number;
  y: number;
  radius: number;
  maxRadius: number;
  color: string;
  alpha: number;
}

const DARK_COLORS = ["#38bdf8", "#10b981", "#818cf8", "#22d3ee"];
const LIGHT_COLORS = ["#0284c7", "#0d9488", "#6366f1", "#0ea5e9"];

export const ParticleField = forwardRef<ParticleFieldHandle, ParticleFieldProps>(
  function ParticleField({ fxMode, isScanning, theme }, ref) {
    const canvasRef = useRef<HTMLCanvasElement | null>(null);
    const fxModeRef = useRef<FxMode>(fxMode);
    const isScanningRef = useRef<boolean>(isScanning);
    const themeRef = useRef<ThemeMode>(theme);
    const sparksRef = useRef<SparkParticle[]>([]);
    const ringsRef = useRef<ShockRing[]>([]);
    const mouseRef = useRef<{ x: number; y: number; active: boolean }>({
      x: -9999,
      y: -9999,
      active: false,
    });
    const scanSweepRef = useRef<number>(0);

    useEffect(() => {
      fxModeRef.current = fxMode;
    }, [fxMode]);

    useEffect(() => {
      isScanningRef.current = isScanning;
    }, [isScanning]);

    useEffect(() => {
      themeRef.current = theme;
    }, [theme]);

    useImperativeHandle(ref, () => ({
      triggerBurst({ x, y, color, secondaryColor, count = 28, ring = true }) {
        const mode = fxModeRef.current;
        const actualCount = mode === "vivid" ? count : Math.min(8, Math.round(count * 0.3));
        for (let i = 0; i < actualCount; i++) {
          const angle = (Math.PI * 2 * i) / actualCount + (Math.random() - 0.5) * 0.45;
          const speed = 1.6 + Math.random() * (mode === "vivid" ? 5.2 : 2.5);
          sparksRef.current.push({
            x,
            y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed - Math.random() * 0.8,
            radius: 1.5 + Math.random() * 2.4,
            color: i % 3 === 0 && secondaryColor ? secondaryColor : color,
            alpha: 0.92,
            decay: 0.019 + Math.random() * 0.016,
          });
        }
        if (ring && mode === "vivid") {
          ringsRef.current.push({
            x,
            y,
            radius: 8,
            maxRadius: 118 + Math.random() * 36,
            color,
            alpha: 0.65,
          });
        }
      },
    }));

    useEffect(() => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      let width = window.innerWidth;
      let height = window.innerHeight;
      let rafId = 0;

      const resize = () => {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        width = window.innerWidth;
        height = window.innerHeight;
        canvas.width = Math.floor(width * dpr);
        canvas.height = Math.floor(height * dpr);
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      };
      resize();

      const ambient: AmbientParticle[] = Array.from({ length: 54 }, (_, i) => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.4,
        vy: (Math.random() - 0.5) * 0.4,
        radius: 1.3 + Math.random() * 2.1,
        colorIndex: i % 4,
        alpha: 0.24 + Math.random() * 0.36,
        twinklePhase: Math.random() * Math.PI * 2,
      }));

      const handleMouseMove = (e: MouseEvent) => {
        mouseRef.current.x = e.clientX;
        mouseRef.current.y = e.clientY;
        mouseRef.current.active = true;
      };
      const handleMouseLeave = () => {
        mouseRef.current.active = false;
      };

      window.addEventListener("resize", resize);
      window.addEventListener("mousemove", handleMouseMove, { passive: true });
      window.addEventListener("mouseleave", handleMouseLeave);

      const render = () => {
        ctx.clearRect(0, 0, width, height);

        const mode = fxModeRef.current;
        const isDark = themeRef.current === "dark";
        const palette = isDark ? DARK_COLORS : LIGHT_COLORS;
        const vivid = mode === "vivid" && !reducedMotion;
        const activeCount = vivid ? ambient.length : 14;
        const mouse = mouseRef.current;

        for (let i = 0; i < activeCount; i++) {
          const p = ambient[i];
          if (!reducedMotion) {
            const speedScale = vivid ? 1.0 : 0.35;
            p.x += p.vx * speedScale;
            p.y += p.vy * speedScale;
            p.twinklePhase += 0.024;

            if (vivid && mouse.active) {
              const dx = mouse.x - p.x;
              const dy = mouse.y - p.y;
              const dist = Math.hypot(dx, dy);
              if (dist > 8 && dist < 155) {
                const pull = (1 - dist / 155) * 0.03;
                p.vx += (dx / dist) * pull;
                p.vy += (dy / dist) * pull;
              }
            }

            p.vx *= 0.992;
            p.vy *= 0.992;
            if (Math.hypot(p.vx, p.vy) < 0.08) {
              p.vx += (Math.random() - 0.5) * 0.06;
              p.vy += (Math.random() - 0.5) * 0.06;
            }
            if (p.x < -10) p.x = width + 10;
            if (p.x > width + 10) p.x = -10;
            if (p.y < -10) p.y = height + 10;
            if (p.y > height + 10) p.y = -10;
          }

          const twinkle = 0.72 + Math.sin(p.twinklePhase) * 0.28;
          const color = palette[p.colorIndex];
          const drawAlpha = p.alpha * twinkle * (vivid ? (isDark ? 1 : 0.78) : 0.45);

          ctx.save();
          ctx.globalAlpha = drawAlpha;
          if (vivid) {
            ctx.shadowBlur = isDark ? 10 : 6;
            ctx.shadowColor = color;
          }
          ctx.fillStyle = color;
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }

        if (vivid) {
          ctx.lineWidth = 0.85;
          for (let i = 0; i < activeCount; i++) {
            const a = ambient[i];
            for (let j = i + 1; j < activeCount; j++) {
              const b = ambient[j];
              const d = Math.hypot(a.x - b.x, a.y - b.y);
              if (d < 125) {
                ctx.strokeStyle = isDark
                  ? `rgba(56, 189, 248, ${(1 - d / 125) * 0.16})`
                  : `rgba(2, 132, 199, ${(1 - d / 125) * 0.13})`;
                ctx.beginPath();
                ctx.moveTo(a.x, a.y);
                ctx.lineTo(b.x, b.y);
                ctx.stroke();
              }
            }
            if (mouse.active) {
              const dm = Math.hypot(a.x - mouse.x, a.y - mouse.y);
              if (dm < 150) {
                ctx.strokeStyle = isDark
                  ? `rgba(56, 189, 248, ${(1 - dm / 150) * 0.34})`
                  : `rgba(2, 132, 199, ${(1 - dm / 150) * 0.25})`;
                ctx.beginPath();
                ctx.moveTo(a.x, a.y);
                ctx.lineTo(mouse.x, mouse.y);
                ctx.stroke();
              }
            }
          }
        }

        if (isScanningRef.current && vivid) {
          scanSweepRef.current = (scanSweepRef.current + 0.025) % (Math.PI * 2);
          const scanY = height * (0.2 + 0.65 * (0.5 - 0.5 * Math.cos(scanSweepRef.current)));
          const centerMinX = width * 0.28;
          const centerMaxX = width * 0.62;
          for (let k = 0; k < 2; k++) {
            sparksRef.current.push({
              x: centerMinX + Math.random() * (centerMaxX - centerMinX),
              y: scanY + (Math.random() - 0.5) * 6,
              vx: (Math.random() - 0.5) * 1.9,
              vy: -0.6 - Math.random() * 1.5,
              radius: 1.3 + Math.random() * 1.6,
              color: isDark ? "#38bdf8" : "#0284c7",
              alpha: 0.9,
              decay: 0.032,
            });
          }
        }

        const nextRings: ShockRing[] = [];
        for (const r of ringsRef.current) {
          r.radius += (r.maxRadius - r.radius) * 0.1 + 1.8;
          r.alpha *= 0.92;
          if (r.alpha > 0.02 && r.radius < r.maxRadius) {
            ctx.save();
            ctx.globalAlpha = r.alpha * (isDark ? 1 : 0.72);
            ctx.strokeStyle = r.color;
            ctx.lineWidth = 2.2;
            ctx.shadowBlur = isDark ? 14 : 8;
            ctx.shadowColor = r.color;
            ctx.beginPath();
            ctx.arc(r.x, r.y, r.radius, 0, Math.PI * 2);
            ctx.stroke();
            ctx.restore();
            nextRings.push(r);
          }
        }
        ringsRef.current = nextRings;

        const nextSparks: SparkParticle[] = [];
        for (const s of sparksRef.current) {
          s.x += s.vx;
          s.y += s.vy;
          s.vx *= 0.955;
          s.vy *= 0.955;
          s.alpha -= s.decay;
          if (s.alpha > 0.02) {
            ctx.save();
            ctx.globalAlpha = s.alpha;
            ctx.fillStyle = s.color;
            ctx.shadowBlur = vivid ? (isDark ? 12 : 6) : 3;
            ctx.shadowColor = s.color;
            ctx.beginPath();
            ctx.arc(s.x, s.y, s.radius, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
            nextSparks.push(s);
          }
        }
        sparksRef.current = nextSparks;

        rafId = window.requestAnimationFrame(render);
      };

      rafId = window.requestAnimationFrame(render);

      return () => {
        window.cancelAnimationFrame(rafId);
        window.removeEventListener("resize", resize);
        window.removeEventListener("mousemove", handleMouseMove);
        window.removeEventListener("mouseleave", handleMouseLeave);
      };
    }, []);

    return <canvas ref={canvasRef} className="particle-canvas" aria-hidden="true" />;
  }
);
