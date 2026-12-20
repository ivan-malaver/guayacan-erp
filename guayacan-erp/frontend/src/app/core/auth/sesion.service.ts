// Servicio de sesión (caso de uso SEG-01): inicia, renueva y cierra la sesión de la persona.
//
// LOS DOS TOKENS (JWT)
// - Acceso: dura poco (minutos). Vive solo en memoria; si alguien roba el celular y abre la app, no queda escrito.
// - Refresco: dura más (días). Se guarda en el almacenamiento local del navegador para que el operario
//   no tenga que ingresar cada vez que abre la PWA en el campo. Con él se pide un token de acceso nuevo.
//
// @Injectable({ providedIn: 'root' }): Angular crea UNA sola instancia para toda la aplicación.
import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';

import { environment } from '../../../environments/environment';
import { Finca, FincaService } from '../finca/finca.service';

/** Forma de la respuesta del backend al iniciar sesión (POST /api/v1/auth/token/). */
interface RespuestaIngreso {
  acceso: string;
  refresco: string;
  predio_id: number | null; // finca por defecto de la persona
  fincas: Finca[]; // fincas a las que tiene acceso
  codigos_respaldo?: string[]; // solo al inscribir el doble factor (SEG-02): se muestran una única vez
}

/** SEG-01 paso 3: administrador y contador reciben un desafío en vez de tokens; con él piden el segundo factor. */
export interface DobleFactor {
  codigo: 'doble_factor_requerido';
  desafio: string; // prueba la contraseña durante 5 minutos
  inscrito: boolean; // false: primero debe inscribir la app autenticadora
}

/** SEG-02 paso 1: secreto para la app autenticadora y la inscripción firmada que se devuelve con el primer código. */
export interface Inscripcion {
  secreto: string;
  uri: string; // otpauth://... (lo que lleva el código QR)
  inscripcion: string;
}

// Nombre con el que se guarda el token de refresco en localStorage
const CLAVE = 'guayacan.sesion';

@Injectable({ providedIn: 'root' })
export class SesionService {
  private readonly http = inject(HttpClient);
  private readonly finca = inject(FincaService);
  readonly acceso = signal<string | null>(null);
  private refresco: string | null = leer();
  // computed(): señal derivada; se recalcula sola cuando cambia «acceso»
  readonly activa = computed(() => this.acceso() !== null);

  /** Envía correo y contraseña. Devuelve null si ya entró, o el desafío si su rol exige doble factor. */
  async ingresar(correo: string, contrasena: string): Promise<DobleFactor | null> {
    // firstValueFrom convierte la respuesta HTTP (Observable) en una promesa para poder usar await
    const r = await firstValueFrom(this.http.post<RespuestaIngreso | DobleFactor>(`${environment.api}/auth/token/`, { correo, contrasena }));
    if ('desafio' in r) {
      return r;
    }
    this.abrir(r);
    return null;
  }

  /** SEG-01 paso 4: entra con el código de la app autenticadora o con un código de respaldo. */
  async verificar(desafio: string, codigo: string): Promise<void> {
    this.abrir(await firstValueFrom(this.http.post<RespuestaIngreso>(`${environment.api}/auth/doble-factor/verificar/`, { desafio, codigo })));
  }

  /** SEG-02 paso 1: pide el secreto para inscribir la app autenticadora. */
  inscribir(desafio: string): Promise<Inscripcion> {
    return firstValueFrom(this.http.post<Inscripcion>(`${environment.api}/auth/doble-factor/inscribir/`, { desafio }));
  }

  /** SEG-02 pasos 2 y 3: con el primer código guarda el factor, abre la sesión y devuelve los 10 códigos de respaldo. */
  async confirmarInscripcion(desafio: string, inscripcion: string, codigo: string): Promise<string[]> {
    const r = await firstValueFrom(this.http.post<RespuestaIngreso>(`${environment.api}/auth/doble-factor/inscribir/`, { desafio, inscripcion, codigo }));
    this.abrir(r);
    return r.codigos_respaldo ?? [];
  }

  /** SEG-02 paso 4: pide el enlace para fijar la contraseña (responde lo mismo exista o no el correo). */
  recuperar(correo: string): Promise<{ detalle: string }> {
    return firstValueFrom(this.http.post<{ detalle: string }>(`${environment.api}/auth/recuperar/`, { correo }));
  }

  /** SEG-02 paso 5: guarda la contraseña nueva con el enlace del correo; el servidor cierra las demás sesiones. */
  confirmarRecuperacion(usuario: string, token: string, contrasena: string): Promise<{ detalle: string }> {
    return firstValueFrom(this.http.post<{ detalle: string }>(`${environment.api}/auth/recuperar/confirmar/`, { usuario, token, contrasena }));
  }

  /** Guarda los tokens y las fincas que devuelve el servidor al abrir la sesión. */
  private abrir(r: RespuestaIngreso): void {
    this.acceso.set(r.acceso);
    this.guardarRefresco(r.refresco);
    this.finca.disponibles.set(r.fincas);
    this.finca.elegir(r.predio_id);
  }

  /** Pide un token de acceso nuevo con el de refresco. Devuelve true si lo logró. */
  async refrescar(): Promise<boolean> {
    if (!this.refresco) {
      return false;
    }
    try {
      // Esta ruta la atiende SimpleJWT, por eso los nombres van en inglés (access, refresh)
      const r = await firstValueFrom(this.http.post<{ access: string; refresh?: string }>(`${environment.api}/auth/token/refrescar/`, { refresh: this.refresco }));
      this.acceso.set(r.access);
      // Si el servidor rota el token de refresco, se guarda el nuevo
      if (r.refresh) {
        this.guardarRefresco(r.refresh);
      }
      return true;
    } catch {
      // Refresco vencido o revocado: se cierra la sesión y tocará ingresar de nuevo
      this.salir();
      return false;
    }
  }

  /** Cierra la sesión en este dispositivo. */
  salir(): void {
    this.acceso.set(null);
    this.guardarRefresco(null);
  }

  private guardarRefresco(valor: string | null): void {
    this.refresco = valor;
    try {
      if (valor) {
        localStorage.setItem(CLAVE, valor);
      } else {
        localStorage.removeItem(CLAVE);
      }
    } catch {
      // Almacenamiento bloqueado (modo privado, por ejemplo): la sesión dura lo que dure la pestaña
    }
  }
}

/** Lee el token de refresco guardado al abrir la aplicación. */
function leer(): string | null {
  try {
    return localStorage.getItem(CLAVE);
  } catch {
    return null;
  }
}
