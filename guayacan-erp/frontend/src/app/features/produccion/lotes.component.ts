// Lotes de pollo (casos de uso PRO-01 y PRO-03): ingreso del lote y, por lote, alimento, pesajes y mortalidad.
//
// DE DÓNDE SALEN LOS DATOS
// - GET /api/v1/produccion/lotes-animal/, /produccion/especies/, /nucleo/zonas/ y /inventario/productos/ (la finca la
//   manda el interceptor en X-Predio; la base solo deja ver la finca de la sesión).
// - El ingreso del lote se envía en línea (POST /produccion/lotes-animal/): lo hace el encargado con señal.
// - Alimento, pesaje y mortalidad van a sus rutas CRUD (PRO-03): el servicio descuenta el alimento del inventario y las
//   aves muertas del lote. La mortalidad es un evento sanitario de tipo «mortalidad».
// shortcut: se envían en línea y no por la cola del celular, porque la sincronización (NUC-05) inserta directo y se salta
// esa lógica (pasa en 17 tablas); volver a capturar() de core/offline cuando la sincronización respete los servicios.
import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';
import { firstValueFrom } from 'rxjs';

import { environment } from '../../../environments/environment';
import { mensajeDeError } from '../../core/errores/errores';

interface Lote {
  id: number;
  codigo: string;
  proposito: string;
  fecha_ingreso: string;
  cantidad_inicial: number;
  cantidad_actual: number;
  estado: string;
}
interface Opcion {
  id: number;
  codigo?: string;
  nombre: string;
  tipo?: string;
}
interface Pagina<T> {
  results: T[];
}

const API = environment.api;
const hoy = (): string => new Date().toLocaleDateString('en-CA'); // AAAA-MM-DD en la hora del celular

@Component({
  selector: 'gy-lotes',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <h1>Lotes de pollo</h1>
    <p><a routerLink="..">← Casos de uso de producción</a></p>
    @if (mensaje()) {
      <p class="ok" role="status">{{ mensaje() }}</p>
    }
    @if (error()) {
      <p class="error" role="alert">{{ error() }}</p>
    }

    <section>
      <h2>Lotes activos</h2>
      @if (lotes().length === 0) {
        <p class="nota">No hay lotes activos.</p>
      }
      <ul class="lotes">
        @for (l of lotes(); track l.id) {
          <li>
            <button type="button" class="lote" [class.elegido]="elegido()?.id === l.id" (click)="elegir(l)">
              {{ l.codigo }} · {{ l.proposito }} · {{ l.cantidad_actual }} de {{ l.cantidad_inicial }} aves · desde {{ l.fecha_ingreso }}
            </button>
          </li>
        }
      </ul>
    </section>

    @if (elegido(); as lote) {
      <section>
        <h2>Lote {{ lote.codigo }}</h2>
        <form [formGroup]="alimento" (ngSubmit)="guardarAlimento()">
          <h3>Alimento</h3>
          <label>Fecha <input type="date" formControlName="fecha" /></label>
          <label>Alimento
            <select formControlName="producto">
              @for (p of insumos(); track p.id) {
                <option [value]="p.id">{{ p.nombre }}</option>
              }
            </select>
          </label>
          <label>Kilos <input type="number" step="0.01" min="0.01" formControlName="cantidad_kg" /></label>
          <label>Origen
            <select formControlName="origen"><option value="comprado">Comprado</option><option value="propio">Propio</option></select>
          </label>
          <button type="submit" [disabled]="alimento.invalid">Guardar alimento</button>
        </form>
        <form [formGroup]="pesaje" (ngSubmit)="guardarPesaje()">
          <h3>Pesaje</h3>
          <label>Fecha <input type="date" formControlName="fecha" /></label>
          <label>Aves pesadas <input type="number" min="1" formControlName="animales_muestreados" /></label>
          <label>Peso promedio (kg) <input type="number" step="0.001" min="0.001" formControlName="peso_promedio_kg" /></label>
          <button type="submit" [disabled]="pesaje.invalid">Guardar pesaje</button>
        </form>
        <form [formGroup]="mortalidad" (ngSubmit)="guardarMortalidad()">
          <h3>Mortalidad</h3>
          <label>Fecha <input type="date" formControlName="fecha" /></label>
          <label>Aves muertas <input type="number" min="1" formControlName="cantidad_afectada" /></label>
          <label>Causa <input formControlName="causa" /></label>
          <button type="submit" [disabled]="mortalidad.invalid">Guardar mortalidad</button>
        </form>
      </section>
    }

    <section>
      <h2>Ingreso de un lote nuevo</h2>
      <form [formGroup]="nuevo" (ngSubmit)="ingresar()">
        <label>Código <input formControlName="codigo" placeholder="PE-2026-01" /></label>
        <label>Especie
          <select formControlName="especie">
            @for (e of especies(); track e.id) {
              <option [value]="e.id">{{ e.nombre }}</option>
            }
          </select>
        </label>
        <label>Galpón
          <select formControlName="zona">
            @for (z of zonas(); track z.id) {
              <option [value]="z.id">{{ z.nombre }}</option>
            }
          </select>
        </label>
        <label>Propósito
          <select formControlName="proposito"><option value="engorde">Engorde</option><option value="postura">Postura</option></select>
        </label>
        <label>Fecha de ingreso <input type="date" formControlName="fecha_ingreso" /></label>
        <label>Aves <input type="number" min="1" formControlName="cantidad_inicial" /></label>
        <button type="submit" [disabled]="nuevo.invalid || enviando()">Registrar lote</button>
      </form>
    </section>
  `,
  styles: `
    section { margin-block: 1.5rem; }
    form { display: grid; gap: 0.75rem; max-width: 28rem; margin-block: 1rem; }
    label { display: grid; gap: 0.25rem; }
    input, select { min-height: 3rem; font-size: 1rem; }
    .lotes { list-style: none; padding: 0; display: grid; gap: 0.5rem; }
    .lote { width: 100%; text-align: left; background: transparent; color: var(--gy-texto); border: 1px solid var(--gy-borde); }
    .lote.elegido { border: 2px solid var(--gy-primario); }
    .ok { color: var(--gy-primario); }
    .error { color: var(--gy-alerta); }
    .nota { color: var(--gy-texto-suave); }
  `,
})
export class LotesComponent {
  private readonly http = inject(HttpClient);
  private readonly fb = inject(FormBuilder).nonNullable;
  readonly lotes = signal<Lote[]>([]);
  readonly especies = signal<Opcion[]>([]);
  readonly zonas = signal<Opcion[]>([]);
  readonly insumos = signal<Opcion[]>([]);
  readonly elegido = signal<Lote | null>(null);
  readonly mensaje = signal<string | null>(null);
  readonly error = signal<string | null>(null);
  readonly enviando = signal(false);

  readonly nuevo = this.fb.group({
    codigo: ['', Validators.required],
    especie: ['', Validators.required],
    zona: ['', Validators.required],
    proposito: ['engorde', Validators.required],
    fecha_ingreso: [hoy(), Validators.required],
    cantidad_inicial: [0, [Validators.required, Validators.min(1)]],
  });
  readonly alimento = this.fb.group({
    fecha: [hoy(), Validators.required],
    producto: ['', Validators.required],
    cantidad_kg: [0, [Validators.required, Validators.min(0.01)]],
    origen: ['comprado', Validators.required],
  });
  readonly pesaje = this.fb.group({
    fecha: [hoy(), Validators.required],
    animales_muestreados: [10, [Validators.required, Validators.min(1)]],
    peso_promedio_kg: [0, [Validators.required, Validators.min(0.001)]],
  });
  readonly mortalidad = this.fb.group({
    fecha: [hoy(), Validators.required],
    cantidad_afectada: [1, [Validators.required, Validators.min(1)]],
    causa: [''],
  });

  constructor() {
    void this.cargar();
  }

  /** Trae los lotes activos y las listas de los formularios. */
  async cargar(): Promise<void> {
    try {
      const [lotes, especies, zonas, productos] = await Promise.all([
        firstValueFrom(this.http.get<Pagina<Lote>>(`${API}/produccion/lotes-animal/`, { params: { tamano: 500 } })),
        firstValueFrom(this.http.get<Pagina<Opcion>>(`${API}/produccion/especies/`, { params: { tamano: 500 } })),
        firstValueFrom(this.http.get<Pagina<Opcion>>(`${API}/nucleo/zonas/`, { params: { tamano: 500 } })),
        firstValueFrom(this.http.get<Pagina<Opcion>>(`${API}/inventario/productos/`, { params: { tamano: 500 } })),
      ]);
      this.lotes.set(lotes.results.filter((l) => l.estado === 'activo'));
      this.especies.set(especies.results);
      this.zonas.set(zonas.results);
      this.insumos.set(productos.results.filter((p) => p.tipo === 'insumo'));
    } catch (e) {
      this.error.set(mensajeDeError(e));
    }
  }

  elegir(lote: Lote): void {
    this.elegido.set(lote);
    this.mensaje.set(null);
  }

  /** PRO-01: registra el lote en línea; la base pone la cantidad actual y avisa por el outbox. */
  async ingresar(): Promise<void> {
    this.enviando.set(true);
    this.error.set(null);
    try {
      const datos = this.nuevo.getRawValue();
      const lote = await firstValueFrom(this.http.post<Lote>(`${API}/produccion/lotes-animal/`,
        { ...datos, especie: Number(datos.especie), zona: Number(datos.zona) }));
      this.lotes.update((l) => [...l, lote]);
      this.elegido.set(lote);
      this.nuevo.reset();
      this.mensaje.set(`Lote ${lote.codigo} registrado con ${lote.cantidad_inicial} aves.`);
    } catch (e) {
      this.error.set(mensajeDeError(e));
    } finally {
      this.enviando.set(false);
    }
  }

  guardarAlimento(): Promise<boolean> {
    const datos = this.alimento.getRawValue();
    return this.registrar('registros-alimentacion', { ...datos, producto: Number(datos.producto) }, this.alimento);
  }

  guardarPesaje(): Promise<boolean> {
    return this.registrar('registros-pesaje', this.pesaje.getRawValue(), this.pesaje);
  }

  async guardarMortalidad(): Promise<void> {
    const datos = this.mortalidad.getRawValue();
    if (await this.registrar('eventos-sanitario', { ...datos, tipo: 'mortalidad' }, this.mortalidad)) {
      // La base ya descontó las aves: se refleja sin volver a pedir la lista
      this.elegido.update((l) => l && { ...l, cantidad_actual: l.cantidad_actual - datos.cantidad_afectada });
      this.lotes.update((ls) => ls.map((l) => (l.id === this.elegido()?.id ? this.elegido()! : l)));
    }
  }

  /** PRO-03: envía el registro del lote elegido; devuelve true si el servidor lo guardó. */
  private async registrar(ruta: string, datos: Record<string, unknown>, formulario: { reset: () => void }): Promise<boolean> {
    this.error.set(null);
    try {
      await firstValueFrom(this.http.post(`${API}/produccion/${ruta}/`, { ...datos, lote_animal: this.elegido()!.id }));
      formulario.reset();
      this.mensaje.set('Guardado.');
      return true;
    } catch (e) {
      const sinSenal = e instanceof HttpErrorResponse && e.status === 0;
      this.error.set(sinSenal ? 'Sin señal: este registro no se guardó. Inténtelo de nuevo cuando haya conexión.' : mensajeDeError(e));
      return false;
    }
  }
}
