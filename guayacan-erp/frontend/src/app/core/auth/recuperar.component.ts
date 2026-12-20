// Pantalla para fijar o recuperar la contraseña (caso de uso SEG-02 pasos 4 y 5). Es pública.
//
// - Sin datos en la dirección: pide el correo y el servidor envía el enlace (responde lo mismo si el correo no existe).
// - Con ?usuario=...&token=... (el enlace del correo, vale 30 minutos): pide la contraseña nueva y la guarda; el servidor
//   cierra las demás sesiones de la persona. También sirve para la primera contraseña de quien creó el administrador.
// Los parámetros de la dirección llegan como input() gracias a withComponentInputBinding() en app.config.ts.
import { Component, inject, input, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { RouterLink } from '@angular/router';

import { mensajeDeError } from '../errores/errores';
import { SesionService } from './sesion.service';

@Component({
  selector: 'gy-recuperar',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="recuperar">
      <h1>Contraseña</h1>
      @if (listo()) {
        <p role="status">{{ listo() }}</p>
        <a routerLink="/ingreso">Ir al ingreso</a>
      } @else if (usuario() && token()) {
        <form (ngSubmit)="guardar()">
          <label>Contraseña nueva <input type="password" [formControl]="contrasena" autocomplete="new-password" /></label>
          <button type="submit" [disabled]="contrasena.invalid || enviando()">Guardar</button>
        </form>
      } @else {
        <form (ngSubmit)="pedir()">
          <p>Le enviaremos un enlace para fijar una contraseña nueva.</p>
          <label>Correo <input type="email" [formControl]="correo" autocomplete="username" /></label>
          <button type="submit" [disabled]="correo.invalid || enviando()">Enviar enlace</button>
          <a routerLink="/ingreso">Volver</a>
        </form>
      }
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
    </div>
  `,
  styles: `
    .recuperar { max-width: 22rem; margin: 3rem auto; padding: 0 1rem; }
    form { display: grid; gap: 1rem; }
    label { display: grid; gap: 0.25rem; }
    input, button { min-height: 3rem; font-size: 1rem; }
    .error { color: var(--gy-alerta); }
  `,
})
export class RecuperarComponent {
  private readonly sesion = inject(SesionService);
  private readonly fb = inject(FormBuilder).nonNullable;
  readonly usuario = input<string>(); // de ?usuario= en el enlace del correo
  readonly token = input<string>(); // de ?token=
  readonly correo = this.fb.control('', [Validators.required, Validators.email]);
  // El servidor aplica las reglas completas (validadores de Django); aquí solo el mínimo de largo
  readonly contrasena = this.fb.control('', [Validators.required, Validators.minLength(8)]);
  readonly listo = signal<string | null>(null);
  readonly error = signal<string | null>(null);
  readonly enviando = signal(false);

  pedir(): Promise<void> {
    return this.enviar(async () => this.listo.set((await this.sesion.recuperar(this.correo.value)).detalle));
  }

  guardar(): Promise<void> {
    return this.enviar(async () =>
      this.listo.set((await this.sesion.confirmarRecuperacion(this.usuario()!, this.token()!, this.contrasena.value)).detalle));
  }

  private async enviar(paso: () => Promise<void>): Promise<void> {
    this.enviando.set(true);
    this.error.set(null);
    try {
      await paso();
    } catch (e) {
      this.error.set(mensajeDeError(e));
    } finally {
      this.enviando.set(false);
    }
  }
}
