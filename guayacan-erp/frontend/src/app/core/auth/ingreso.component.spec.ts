// Pruebas de la pantalla de ingreso (SEG-01 y SEG-02) y de la de contraseña. Se corren con:  npm test
// HttpTestingController hace de servidor: cada prueba decide qué responde la API.
import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { provideZonelessChangeDetection } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter, Router } from '@angular/router';

import { environment } from '../../../environments/environment';
import { IngresoComponent } from './ingreso.component';
import { RecuperarComponent } from './recuperar.component';
import { SesionService } from './sesion.service';

const TOKENS = { acceso: 'a', refresco: 'r', predio_id: 1, fincas: [{ predio_id: 1, nombre: 'Finca', rol: 'contador' }] };

describe('IngresoComponent (SEG-01 y SEG-02)', () => {
  let servidor: HttpTestingController;
  let pantalla: ComponentFixture<IngresoComponent>;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    servidor = TestBed.inject(HttpTestingController);
    spyOn(TestBed.inject(Router), 'navigateByUrl').and.resolveTo(true);
    pantalla = TestBed.createComponent(IngresoComponent);
    pantalla.componentInstance.form.setValue({ correo: 'contadora@finca.co', contrasena: 'Clave-larga-2026' });
    pantalla.componentInstance.codigo.setValue('123456');
  });

  afterEach(() => servidor.verify()); // ninguna petición quedó sin responder

  /** Responde la petición pendiente a esa ruta y espera a que la pantalla se actualice. */
  async function responder(ruta: string, cuerpo: object, estado = 200): Promise<string> {
    servidor.expectOne(`${environment.api}${ruta}`).flush(cuerpo, { status: estado, statusText: 'x' });
    await pantalla.whenStable();
    pantalla.detectChanges();
    return (pantalla.nativeElement as HTMLElement).textContent ?? '';
  }

  it('sin doble factor entra directo con los tokens', async () => {
    const hecho = pantalla.componentInstance.ingresar();
    await responder('/auth/token/', TOKENS);
    await hecho;
    expect(TestBed.inject(SesionService).activa()).toBeTrue();
    expect(TestBed.inject(Router).navigateByUrl).toHaveBeenCalledWith('/');
  });

  it('con doble factor inscrito pide el código y entra con él', async () => {
    const ingreso = pantalla.componentInstance.ingresar();
    await responder('/auth/token/', { codigo: 'doble_factor_requerido', desafio: 'd1', inscrito: true });
    await ingreso;
    expect(pantalla.componentInstance.paso()).toBe('codigo');
    expect(TestBed.inject(SesionService).activa()).toBeFalse(); // la contraseña sola no da tokens
    const verificar = pantalla.componentInstance.verificar();
    const peticion = servidor.expectOne(`${environment.api}/auth/doble-factor/verificar/`);
    expect(peticion.request.body).toEqual({ desafio: 'd1', codigo: '123456' });
    peticion.flush(TOKENS);
    await verificar;
    expect(TestBed.inject(SesionService).activa()).toBeTrue();
  });

  it('la primera vez inscribe la app y muestra los códigos de respaldo', async () => {
    const ingreso = pantalla.componentInstance.ingresar();
    await responder('/auth/token/', { codigo: 'doble_factor_requerido', desafio: 'd2', inscrito: false });
    const texto = await responder('/auth/doble-factor/inscribir/', { secreto: 'ABCDEF', uri: 'otpauth://x', inscripcion: 'i1' });
    await ingreso;
    expect(texto).toContain('ABCDEF');
    const confirmar = pantalla.componentInstance.confirmarInscripcion();
    const peticion = servidor.expectOne(`${environment.api}/auth/doble-factor/inscribir/`);
    expect(peticion.request.body).toEqual({ desafio: 'd2', inscripcion: 'i1', codigo: '123456' });
    peticion.flush({ ...TOKENS, codigos_respaldo: ['11111111', '22222222'] });
    await confirmar;
    pantalla.detectChanges();
    expect(pantalla.nativeElement.textContent).toContain('22222222');
  });

  it('un código errado muestra el motivo del servidor y deja repetir', async () => {
    const ingreso = pantalla.componentInstance.ingresar();
    await responder('/auth/token/', { codigo: 'doble_factor_requerido', desafio: 'd3', inscrito: true });
    await ingreso;
    const verificar = pantalla.componentInstance.verificar();
    const texto = await responder('/auth/doble-factor/verificar/', { codigo: 'codigo_invalido', detalle: 'El código no es válido.' }, 401);
    await verificar;
    expect(texto).toContain('El código no es válido.');
    expect(pantalla.componentInstance.paso()).toBe('codigo');
  });
});

describe('RecuperarComponent (SEG-02)', () => {
  let servidor: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideZonelessChangeDetection(), provideHttpClient(), provideHttpClientTesting(), provideRouter([])],
    });
    servidor = TestBed.inject(HttpTestingController);
  });

  afterEach(() => servidor.verify());

  it('sin enlace pide el correo y muestra la respuesta del servidor', async () => {
    const pantalla = TestBed.createComponent(RecuperarComponent);
    pantalla.componentInstance.correo.setValue('alguien@finca.co');
    const pedir = pantalla.componentInstance.pedir();
    servidor.expectOne(`${environment.api}/auth/recuperar/`).flush({ detalle: 'Si el correo está registrado, le llegará un enlace' });
    await pedir;
    pantalla.detectChanges();
    expect(pantalla.nativeElement.textContent).toContain('le llegará un enlace');
  });

  it('con el enlace guarda la contraseña y muestra el error de validación del servidor', async () => {
    const pantalla = TestBed.createComponent(RecuperarComponent);
    pantalla.componentRef.setInput('usuario', 'MQ');
    pantalla.componentRef.setInput('token', 't1');
    pantalla.componentInstance.contrasena.setValue('corta123');
    const guardar = pantalla.componentInstance.guardar();
    const peticion = servidor.expectOne(`${environment.api}/auth/recuperar/confirmar/`);
    expect(peticion.request.body).toEqual({ usuario: 'MQ', token: 't1', contrasena: 'corta123' });
    peticion.flush({ contrasena: ['La contraseña es muy común.'] }, { status: 400, statusText: 'x' });
    await guardar;
    pantalla.detectChanges();
    expect(pantalla.nativeElement.textContent).toContain('La contraseña es muy común.');
  });
});
