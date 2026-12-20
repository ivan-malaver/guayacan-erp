// Pantalla de ingreso (casos de uso SEG-01 y SEG-02): correo y contraseña y, si el rol lo exige (administrador y
// contador), el segundo factor. La primera vez se inscribe la app autenticadora y se entregan 10 códigos de respaldo.
//
// CONCEPTOS
// - Formulario reactivo (FormBuilder): el formulario y sus validaciones se definen en el código, no en el HTML.
//   «nonNullable» hace que los campos nunca queden en null, siempre texto (vacío si se borra).
// - [formGroup], formControlName: enlazan cada <input> con su campo del formulario.
// - paso: señal con la etapa visible (credenciales → código → inscribir → respaldo). Cada etapa es un @if del template.
import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { mensajeDeError } from '../errores/errores';
import { DobleFactor, Inscripcion, SesionService } from './sesion.service';

type Paso = 'credenciales' | 'codigo' | 'inscribir' | 'respaldo';

@Component({
  selector: 'gy-ingreso',
  imports: [ReactiveFormsModule, RouterLink],
  template: `
    <div class="ingreso">
      <h1>GuayacanERP</h1>
      @switch (paso()) {
        @case ('credenciales') {
          <form [formGroup]="form" (ngSubmit)="ingresar()">
            <!-- autocomplete ayuda a que el navegador recuerde el usuario y la contraseña -->
            <label>Correo <input type="email" formControlName="correo" autocomplete="username" /></label>
            <label>Contraseña <input type="password" formControlName="contrasena" autocomplete="current-password" /></label>
            <!-- El botón se desactiva si faltan datos o si ya se está enviando (evita doble clic) -->
            <button type="submit" [disabled]="form.invalid || enviando()">Ingresar</button>
            <a routerLink="/recuperar">¿Olvidó la contraseña?</a>
          </form>
        }
        @case ('codigo') {
          <form (ngSubmit)="verificar()">
            <p>Escriba el código de 6 dígitos de su app autenticadora, o uno de sus códigos de respaldo.</p>
            <label>Código <input [formControl]="codigo" inputmode="numeric" autocomplete="one-time-code" /></label>
            <button type="submit" [disabled]="codigo.invalid || enviando()">Entrar</button>
          </form>
        }
        @case ('inscribir') {
          <form (ngSubmit)="confirmarInscripcion()">
            <p>Su rol exige doble factor. Agregue esta cuenta en su app autenticadora (Google Authenticator, Microsoft
              Authenticator u otra) con la clave y escriba el primer código que muestre.</p>
            <!-- shortcut: sin dibujo QR (no hay librería instalada); la clave se escribe a mano, agregar un QR si se aprueba la dependencia -->
            <p class="clave">Clave: <code>{{ inscripcion()?.secreto }}</code></p>
            <label>Código <input [formControl]="codigo" inputmode="numeric" autocomplete="one-time-code" /></label>
            <button type="submit" [disabled]="codigo.invalid || enviando()">Confirmar</button>
          </form>
        }
        @case ('respaldo') {
          <section>
            <p>Guarde estos códigos de respaldo en un lugar seguro. Cada uno sirve una sola vez si pierde el celular, y no
              se volverán a mostrar.</p>
            <ul class="respaldo">
              @for (c of respaldo(); track c) {
                <li><code>{{ c }}</code></li>
              }
            </ul>
            <button type="button" (click)="continuar()">Ya los guardé</button>
          </section>
        }
      }
      @if (error()) {
        <!-- role="alert" hace que los lectores de pantalla lean el error en voz alta -->
        <p class="error" role="alert">{{ error() }}</p>
      }
    </div>
  `,
  styles: `
    .ingreso { max-width: 22rem; margin: 3rem auto; padding: 0 1rem; }
    form, section { display: grid; gap: 1rem; }
    label { display: grid; gap: 0.25rem; }
    input, button { min-height: 3rem; font-size: 1rem; }
    .clave code { font-size: 1.1rem; word-break: break-all; }
    .respaldo { columns: 2; font-size: 1.1rem; }
    .error { color: var(--gy-alerta); }
  `,
})
export class IngresoComponent {
  private readonly sesion = inject(SesionService);
  private readonly router = inject(Router);
  private readonly fb = inject(FormBuilder).nonNullable;
  // Campos del formulario con sus reglas: correo obligatorio y con formato válido; contraseña obligatoria
  readonly form = this.fb.group({
    correo: ['', [Validators.required, Validators.email]],
    contrasena: ['', Validators.required],
  });
  // El código de la app (6 dígitos) o uno de respaldo (8)
  readonly codigo = this.fb.control('', [Validators.required, Validators.pattern(/^\s*\d[\d ]{5,9}\s*$/)]);
  readonly paso = signal<Paso>('credenciales');
  readonly inscripcion = signal<Inscripcion | null>(null);
  readonly respaldo = signal<string[]>([]);
  readonly error = signal<string | null>(null); // mensaje de error visible (o null)
  readonly enviando = signal(false); // true mientras se espera la respuesta del servidor
  private desafio = '';

  /** Envía las credenciales; si el rol exige doble factor pasa a pedir el código (o a inscribir la app). */
  ingresar(): Promise<void> {
    return this.enviar(async () => {
      const { correo, contrasena } = this.form.getRawValue();
      const doble: DobleFactor | null = await this.sesion.ingresar(correo, contrasena);
      if (!doble) {
        await this.router.navigateByUrl('/');
        return;
      }
      this.desafio = doble.desafio;
      if (doble.inscrito) {
        this.paso.set('codigo');
      } else {
        this.inscripcion.set(await this.sesion.inscribir(doble.desafio));
        this.paso.set('inscribir');
      }
    });
  }

  /** SEG-01 paso 4: entra con el código. */
  verificar(): Promise<void> {
    return this.enviar(async () => {
      await this.sesion.verificar(this.desafio, this.codigo.value.replace(/\s/g, ''));
      await this.router.navigateByUrl('/');
    });
  }

  /** SEG-02 pasos 2 y 3: confirma la app con el primer código y muestra los códigos de respaldo. */
  confirmarInscripcion(): Promise<void> {
    return this.enviar(async () => {
      this.respaldo.set(await this.sesion.confirmarInscripcion(this.desafio, this.inscripcion()!.inscripcion, this.codigo.value.trim()));
      this.paso.set('respaldo');
    });
  }

  continuar(): Promise<boolean> {
    return this.router.navigateByUrl('/');
  }

  /** Ejecuta un paso: desactiva el botón mientras espera y traduce el error del servidor a un mensaje entendible. */
  private async enviar(paso: () => Promise<void>): Promise<void> {
    this.enviando.set(true);
    this.error.set(null);
    try {
      await paso();
    } catch (e) {
      this.error.set(mensajeDeError(e));
    } finally {
      // «finally» se ejecuta siempre, haya error o no: vuelve a habilitar el botón
      this.enviando.set(false);
    }
  }
}
